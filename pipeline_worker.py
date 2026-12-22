import triage
from urllib.parse import quote
import nlp
import json, time, re, threading, logging
from contextlib import closing, contextmanager, asynccontextmanager
from collections import Counter
from datetime import timezone
import httpx
from fastapi import HTTPException,Request
from fastapi.responses import FileResponse
from engine import model,terms,classify,compare
from insights import analyze

import subprocess, os
import sys

def mac_public(url):
    host=httpx.URL(url).host
    if host not in ('api.github.com','hn.algolia.com'):
        raise ValueError('Unsupported feed host')
    retried=False
    for _ in range(5):
        dest=httpx.URL(url)
        if dest.scheme!='https' or dest.host!=host or dest.port is not None or dest.userinfo:
            raise ValueError('Unexpected feed redirect destination')
        try:
            out=subprocess.run(['/usr/bin/curl','-q','-sS','--proto','=https',
                '--connect-timeout','6','--max-time','15','--max-filesize','5000000',
                '-A','PulseLens/9.1','-w','\n%{http_code}\n%{redirect_url}',str(dest)],
                capture_output=True,timeout=17,env={k:v for k,v in os.environ.items() if k.upper() in ("HOME","HTTPS_PROXY","HTTP_PROXY","NO_PROXY","ALL_PROXY","SSL_CERT_FILE","CURL_CA_BUNDLE")})
        except (OSError,subprocess.TimeoutExpired) as error:
            raise ValueError('Feed connection failed. macOS curl unavailable or timed out.') from error
        if out.returncode==7 and not retried:
            retried=True
            time.sleep(2)
            continue
        if out.returncode:
            raise ValueError(f'{host} failed via Python and macOS curl (exit {out.returncode}). Check network or proxy availability.')
        body,status,location=out.stdout.rsplit(b'\n',2)
        if status in (b'301',b'302',b'303',b'307',b'308') and location:
            url=location.decode()
            continue
        if status!=b'200':
            raise ValueError(f'Public feed fallback returned HTTP {status.decode()}. Check public access and rate limits.')
        if len(body)>5000000:raise ValueError('Feed exceeds 5 MB')
        result=json.loads(body)
        if host=='hn.algolia.com':
            if not isinstance(result,dict) or not isinstance(result.get('hits'),list):
                raise ValueError('Invalid Hacker News response')
            return result
        if not isinstance(result,list):raise ValueError('Expected a GitHub list')
        return result
    raise ValueError('Too many feed redirects')

class Page(list):
    more=False

def fetch(kind,target,page=1):
    if kind=='github':
        url=f'https://api.github.com/repos/{target}/issues?state=all&sort=created&direction=desc&per_page=100'
    elif kind=='comments':
        url=f'https://api.github.com/repos/{target}/issues/comments?sort=created&direction=desc&per_page=100'
    elif kind=='hn':
        url='https://hn.algolia.com/api/v1/search_by_date?tags=comment&hitsPerPage=100&query='+quote(target)
    else:
        country,app=target.split('/')
        url=f'https://itunes.apple.com/{country}/rss/customerreviews/page=1/id={app}/sortby=mostrecent/json'
    if kind!='apple':
        url+='&page='+str(page-1 if kind=='hn' else page)
    headers={'User-Agent':'PulseLens-local/6'}
    if kind in ('github','comments') and nlp.config('GITHUB_TOKEN'):
        headers['Authorization']='Bearer '+nlp.config('GITHUB_TOKEN')
    for attempt in range(3):
        try:
            try:
                if attempt==0 and sys.platform=='darwin' and kind in ('github','comments','hn') and 'Authorization' not in headers:
                    try:
                        data=mac_public(url)
                    except ValueError as err:
                        if 'HTTP ' in str(err):
                            raise
                        logging.warning('macOS curl failed for %s, trying Python',kind)
                        data=read_feed(url,headers)
                else:
                    data=read_feed(url,headers)
            except (httpx.ConnectError,httpx.TimeoutException,httpx.RemoteProtocolError):
                if attempt!=2 or sys.platform!='darwin' or kind not in ('github','comments','hn'):
                    raise
                logging.warning('Retrying public feed with macOS curl without credentials')
                data=mac_public(url)
            result=Page(normalize(kind,target,data))
            result.more=(kind in ('github','comments') and len(data)==100) or (kind=='hn' and data.get('nbPages',0)>page)
            return result
        except (httpx.ConnectError,httpx.TimeoutException,httpx.RemoteProtocolError) as exc:
            if attempt==2:
                host=httpx.URL(url).host
                raise ValueError(f'{host} unreachable after 3 attempts ({type(exc).__name__}). Check network and proxy settings. {str(exc)[:70]}') from exc
        except httpx.HTTPStatusError as exc:
            code=exc.response.status_code
            if code in (403,429):
                raise ValueError(f'HTTP {code}: provider denied access or rate limit reached. Check permissions and polling interval.') from exc
            if code not in (502,503,504) or attempt==2:
                raise
        time.sleep(2**attempt)

def read_feed(url,headers,hops=0):
    with httpx.stream('GET',url,timeout=12,headers=headers,follow_redirects=False) as response:
        if response.status_code in (301,302,303,307,308):
            if hops>=4 or not response.headers.get('location'):
                raise ValueError('Feed redirect loop or missing destination')
            original=httpx.URL(url)
            dest=original.join(response.headers['location'])
            if dest.scheme!='https' or dest.host!=original.host or dest.port!=original.port or dest.userinfo:
                raise ValueError('Unexpected feed redirect destination')
            response.close()
            return read_feed(str(dest),headers,hops+1)
        response.raise_for_status()
        data=bytearray()
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data)>5000000:
                raise ValueError('Feed exceeds 5 MB')
    return json.loads(data)

def normalize(kind,target,data):
    if kind=='hn':
        return [dict(source='Hacker News',product=target,timestamp=r['created_at'],external=r['objectID'],text=r['comment_text'][:4000]) for r in data['hits'] if r.get('comment_text')]
    if kind=='comments':
        return [dict(source='GitHub comments',product=target,timestamp=r['created_at'],external=r['id'],text=r['body'][:4000]) for r in data if r.get('body')]
    if kind=='github':
        return [dict(source='GitHub issues',external=r.get('id'),product=target,timestamp=r['created_at'],
          text=(r['title']+' '+(r.get('body') or ''))[:4000]) for r in data if 'pull_request' not in r]
    return [dict(source='App Store',external=r.get('id',{}).get('label'),product=target,timestamp=r['updated']['label'],
      text=r['content']['label'][:4000],rating=r['im:rating']['label'])
      for r in data['feed'].get('entry',[]) if 'im:rating' in r]

def install(m):
    app=m.app
    @contextmanager
    def db():
        with closing(m.connect()) as c,c:
            yield c
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS archive(job INTEGER PRIMARY KEY, records TEXT);
        CREATE TABLE IF NOT EXISTS incomplete_feed(kind text,target text,primary key(kind,target));
        CREATE TABLE IF NOT EXISTS seen(kind text,target text,external text,primary key(kind,target,external));
        CREATE TABLE IF NOT EXISTS arrivals(review integer primary key,at real);
        CREATE INDEX IF NOT EXISTS arrival_time ON arrivals(at);
        CREATE TRIGGER IF NOT EXISTS track_insert AFTER INSERT ON feedback WHEN new.demo=0
        BEGIN INSERT OR REPLACE INTO arrivals VALUES(new.id,strftime('%s','now')); END;
        CREATE TABLE IF NOT EXISTS rejected(job INTEGER,line INTEGER,reason TEXT,PRIMARY KEY(job,line));
        CREATE TABLE IF NOT EXISTS feelings(review INTEGER PRIMARY KEY,emotion TEXT);
        CREATE TABLE IF NOT EXISTS notices(job INTEGER PRIMARY KEY,summary TEXT,resolved INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP,
          kind TEXT,target TEXT,raw BLOB,status TEXT DEFAULT 'queued',steps TEXT DEFAULT '[]');
        CREATE TABLE IF NOT EXISTS feeds(kind TEXT,target TEXT,due REAL,PRIMARY KEY(kind,target));
        """)
        if 'seconds' not in {r[1] for r in c.execute('pragma table_info(feeds)')}:
            c.execute('alter table feeds add column seconds integer default 3600')
        c.execute('create index if not exists feed_jobs on jobs(kind,target,id)')
        c.execute('create index if not exists recent_feedback on feedback(demo,id)')
    stop=threading.Event()
    heartbeat=[0]

    @app.get('/submit')
    def form():
        return FileResponse(m.ROOT/'submit.html')

    @app.post('/api/intake')
    def intake(item:dict):
        from datetime import datetime
        item.setdefault('timestamp',datetime.now(timezone.utc).isoformat())
        try:
            f=m.Feedback(**item)
        except ValueError:
            raise HTTPException(422,'Check source, text, date and rating')
        with db() as c:
            return {'id':enqueue(c,'intake',f.product,f.model_dump_json().encode())}

    @app.get('/api/live')
    def live():
        with db() as c:
            recent=[dict(r) for r in c.execute("select id,source,product,substr(text,1,140) text,label,timestamp from feedback where demo=0 order by id desc limit 6")]
            feeds=[]
            for f in c.execute('select * from feeds'):
                r=c.execute('select id,status,created,steps from jobs where kind=? and target=? order by id desc limit 1',(f['kind'],f['target'])).fetchone()
                steps=json.loads(r['steps']) if r else []
                feeds.append(dict(f,status=r['status'] if r else 'waiting',checked=r['created'] if r else None,
                    error=next((s['error'] for s in steps if 'error' in s),None),
                    stage=steps[-1]['name'] if steps else None,
                    job_id=r['id'] if r else None,
                    added=next((s.get('rows') for s in steps if s['name']=='SQLite database'),0 if r and r['status']=='complete' else None),
                    received=steps[0].get('rows') if steps else None))
            return dict(last_minute=c.execute('select count(*) from arrivals where at>=?',(time.time()-60,)).fetchone()[0],recent=recent,feeds=feeds,worker=time.time()-heartbeat[0]<15,
                        now=time.time(),pending=c.execute("select count(*) from jobs where status in ('running','queued')").fetchone()[0])

    @app.post('/api/sync')
    def sync(kind:str,target:str):
        with db() as c:
            if not c.execute('update feeds set due=0 where kind=? and target=?',(kind,target)).rowcount:
                raise HTTPException(404,'Feed not scheduled')
        return True

    def enqueue(c,kind,target='',raw=None):
        return c.execute('insert into jobs(kind,target,raw) values(?,?,?)',(kind,target,raw)).lastrowid

    @app.get('/api/audit/{job}')
    def audit(job:int):
        with db() as c:
            return [dict(r) for r in c.execute('select line,reason from rejected where job=? order by line',(job,))]

    @app.post('/api/resolve/{job}')
    def resolve(job:int):
        with db() as c:
            c.execute('update notices set resolved=1-resolved where job=?',(job,))
        return True

    @app.get('/api/studio')
    def state():
        with db() as c:
            jobs=c.execute("""select id,created,kind,target,status,steps from jobs
                where status in ('queued','running','paused') or id in
                (select id from jobs order by id desc limit 30) order by id desc""")
            return dict(alerts=[dict(r) for r in c.execute('select n.*,j.kind,j.created from notices n join jobs j on j.id=n.job order by n.job desc limit 50')],jobs=[dict(r,steps=json.loads(r['steps'])) for r in jobs],
                        feeds=[dict(r) for r in c.execute('select * from feeds')])

    @app.post('/api/studio/run')
    async def run(request:Request,kind:str,target:str='',hourly:bool=False,seconds:int=0):
        patterns={'apple':r'[a-z]{2}/[0-9]{1,16}','github':r'[A-Za-z0-9_-]{1,39}/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}'}
        patterns.update(comments=patterns['github'],hn=r'[a-zA-Z0-9][a-zA-Z0-9 ._+-]{0,69}')
        raw=None
        if kind in patterns:
            if not re.fullmatch(patterns[kind],target):
                raise HTTPException(422,'Use owner/repository or country/appID such as us/123456')
        elif kind in ('csv','xlsx'):
            body=bytearray()
            async for part in request.stream():
                if len(body)+len(part)>5000000:
                    raise HTTPException(413,'Maximum 5 MB')
                body.extend(part)
            raw=bytes(body)
            target=''
        elif kind!='demo':
            raise HTTPException(422,'Unknown source')
        with db() as c:
            if seconds not in (0,90,300,900,3600):
                raise HTTPException(422,'Unsupported interval')
            if (hourly or seconds) and kind in patterns:
                seconds=seconds or 3600
                c.execute('insert or replace into feeds values(?,?,?,?)',(kind,target,time.time()+seconds,seconds))
            return {'id':enqueue(c,kind,target,raw)}

    @app.post('/api/studio/unsubscribe')
    def remove(kind:str,target:str):
        with db() as c:
            c.execute('delete from feeds where kind=? and target=?',(kind,target))
        return True

    @app.post('/api/studio/{job}/{action}')
    def control(job:int,action:str):
        with db() as c:
            if action not in ('pause','resume','retry'):
                raise HTTPException(400,'Unknown action')
            old={'pause':('running','queued'),'resume':('paused','paused'),'retry':('failed','failed')}[action]
            changed=c.execute('update jobs set status=? where id=? and status in (?,?)',
                ('paused' if action=='pause' else 'queued',job,*old))
            if not changed.rowcount:
                raise HTTPException(409,'Run already changed. Refresh and retry.')
        return {'id':job}

    class Held(Exception): pass

    def execute(job):
        j,k,t=job['id'],job['kind'],job['target']
        demo=k=='demo'
        steps=[]
        def checkpoint():
            with db() as c:
                if c.execute('select status from jobs where id=?',(j,)).fetchone()[0]=='paused':
                    raise Held()
        @contextmanager
        def stage(name):
            checkpoint()
            start=time.monotonic()
            info=dict(name=name,state='running')
            steps.append(info)
            with db() as c:
                c.execute('update jobs set steps=? where id=?',(json.dumps(steps),j))
            try:
                yield info
                info.update(state='complete')
            except Exception:
                info.update(state='failed')
                raise
            finally:
                info['ms']=round((time.monotonic()-start)*1000,1)
                with db() as c:
                    c.execute('update jobs set steps=? where id=?',(json.dumps(steps),j))
        try:
            with stage('Data ingestion') as s:
                rows=[json.loads(job['raw'])] if k=='intake' else fetch(k,t) if k in ('github','apple','comments','hn') else m.parse_file(
                    (m.ROOT/'example.csv').read_bytes() if demo else job['raw'],
                    'csv' if demo else k,demo,k,False,True)
                partial=False
                pages=1
                if k in ('github','comments','hn'):
                    batch=rows
                    rows=list(batch)
                    with db() as c:
                        recovery=c.execute('select 1 from incomplete_feed where kind=? and target=?',(k,t)).fetchone()
                        while getattr(batch,'more',False) and pages<3:
                            if not recovery and any(c.execute('select 1 from seen where kind=? and target=? and external=?',(k,t,str(r['external']))).fetchone() for r in batch if r.get('external')):
                                break
                            try:
                                batch=fetch(k,t,pages+1)
                            except (ValueError,httpx.HTTPError) as exc:
                                if not rows:
                                    raise
                                partial=True
                                s.update(error=f'Partial fetch. Page {pages+1} failed ({type(exc).__name__}). Retrying on next sync.')
                                break
                            pages+=1
                            rows.extend(batch)
                    s.update(pages=pages,limit_reached=bool(pages==3 and getattr(batch,'more',False)))
                channels=Counter()
                for row in rows:
                    name=str(row.get('source','')).lower()
                    category='Social media' if any(x in name for x in ('hacker news','social','twitter','reddit','instagram','mastodon','bluesky')) else 'Support tickets' if any(x in name for x in ('ticket','help','support','github')) else 'Customer reviews' if 'review' in name or 'store' in name else 'Other'
                    channels[category]+=1
                s.update(rows=len(rows),channels=channels)
                if not rows and k in ('apple','github','comments','hn'):
                    s.update(note='No new source records')
                elif not 1<=len(rows)<=5000:
                    raise ValueError('Expected 1–5000 records. Check source or export.')
            if not rows:
                with db() as c:
                    c.execute("update jobs set status='complete' where id=?",(j,))
                return
            with stage('Raw data storage') as s,db() as c:
                c.execute('insert or replace into archive values(?,?)',(j,json.dumps(rows,default=str)))
                s.update(rows=len(rows),archive=j)
            with stage('Data cleaning') as s:
                import unicodedata
                changed=0
                for row in rows:
                    for key in ('text','source','product'):
                        if isinstance(row.get(key),str):
                            old=row[key]
                            row[key]=' '.join(unicodedata.normalize('NFC',old.replace(chr(0),' ')).split())
                            changed+=old!=row[key]
                s.update(rows=len(rows),normalized_fields=changed)
            with stage('Validation') as s:
                errors=[]
                valid=[]
                identities=[]
                for i,row in enumerate(rows,2):
                    try:
                        f=m.Feedback(**row)
                        dt=f.timestamp
                        dt=dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
                        if not 1900<=dt.year<=2100: raise ValueError()
                        identities.append(str(row['external']) if k in ('github','comments','hn','apple') and row.get('external') else None)
                        valid.append((demo,f.source,f.product,dt.isoformat(),f.text,f.rating))
                    except (ValueError,OverflowError) as exc:
                        reason='Date outside supported range'
                        if hasattr(exc,'errors'):
                            reason=', '.join(str(e['loc'][0])+' '+e['msg'] for e in exc.errors())
                        errors.append((j,i,reason))
                s.update(rows=len(valid),invalid=len(errors))
            with stage('Rejected records') as s,db() as c:
                c.execute('delete from rejected where job=?',(j,))
                c.executemany('insert into rejected values(?,?,?)',errors)
                s.update(rows=len(errors))
            with stage('Deduplication') as s,db() as c:
                if not valid: raise ValueError('All rows rejected. Inspect Rejected records and correct the file.')
                fresh={}
                ids=set()
                for row,ext in zip(valid,identities):
                    if ext:
                        if ext in ids or c.execute('select 1 from seen where kind=? and target=? and external=?',(k,t,ext)).fetchone():
                            continue
                        ids.add(ext)
                    if not c.execute('select 1 from feedback where demo=? and source=? and product=? and timestamp=? and text=?',row[:5]).fetchone():
                        fresh.setdefault(row[:5],row)
                s.update(rows=len(fresh),skipped=len(valid)-len(fresh))
            with stage('NLP processing') as s:
                texts=[triage.clean(r[4]) for r in fresh.values()]
                tokens=[re.findall("[a-z]+",x.casefold()) for x in texts]
                flags=[triage.assess(x) for x in texts]
                urgent=[x for x in flags if x['severity'] in ('Critical','High')]
                s.update(severity=Counter(x['severity'] for x in flags),categories=Counter(x['category'] for x in flags))
                s.update(rows=len(tokens),tokens=sum(map(len,tokens)))
            with stage('Sentiment analysis') as s:
                predictions=nlp.run(texts)
                scores=[r['score'] for r in predictions]
                labels=[r['label'] for r in predictions]
                s.update(rows=len(scores),labels=Counter(labels),engine=nlp.status()['engine'],
                         decisions=Counter(r.get('decision','RoBERTa') for r in predictions))
            with stage('Topic extraction') as s:
                topics=[(Counter(terms[w] for w in words if w in terms).most_common(1) or [('Other',0)])[0][0] for words in tokens]
                s.update(rows=len(tokens),topics=Counter(topics))
            with stage('Emotion detection') as s:
                lex={'Joy':'love happy great excellent fantastic delighted', 'Anger':'hate furious angry awful horrible terrible',
                     'Frustration':'frustrated annoying broken crashes disappointed slow','Fear':'worried scared fear anxious',
                     'Sadness':'sad unhappy upset miserable','Surprise':'surprised unexpected shocked'}
                lookup={w:key for key,words in lex.items() for w in words.split()}
                emotions=[(Counter(lookup[w] for w in words if w in lookup).most_common(1) or [('Unclear',0)])[0][0] for words in tokens]
                s.update(rows=len(tokens),emotions=Counter(emotions))
            with stage('SQLite database') as s,db() as c:
                values=[(*r,topic,score,label) for r,topic,score,label in zip(fresh.values(),topics,scores,labels)]
                inserted=c.executemany("""insert into feedback(demo,source,product,timestamp,text,rating,topic,score,label)
                    values(?,?,?,?,?,?,?,?,?) on conflict do nothing""",values)
                count=inserted.rowcount
                if partial:
                    c.execute('insert or ignore into incomplete_feed values(?,?)',(k,t))
                else:
                    c.execute('delete from incomplete_feed where kind=? and target=?',(k,t))
                c.executemany('insert or ignore into seen values(?,?,?)',[(k,t,key) for key in ids])
                c.executemany('''insert or ignore into feelings(review,emotion)
                    select id,? from feedback where demo=? and source=? and product=? and timestamp=? and text=?''',
                    [(emotion,*key) for key,emotion in zip(fresh,emotions)])
                summary=dict(total=len(valid),inserted=count,duplicates=len(valid)-count,
                    sources=Counter(r[1] for r in valid),labels=Counter(r[-1] for r in values))
                c.execute('insert into runs(demo,origin,details) values(?,?,?)',(demo,'Studio #'+str(j),json.dumps(summary)))
                s.update(rows=count)
            with stage('Sentiment drift') as s:
                scope=t if k in ('apple','github','comments','hn') else ''
                d=m.report(demo=demo,product=scope,days=7,page=0,deep=False)
                s.update(**d['summary'],end=str(d['end']),scope=scope or 'All products')
            with stage('Root cause investigation') as s:
                d=m.report(demo=demo,product=scope,days=7,page=0,deep=True,end=d['end'])
                drivers=[a for a in d['insights']['aspects'] if a['rising']]
                s.update(hypotheses=[a['name'] for a in drivers],sample=d['insights']['sizes'])
            with stage('Alerts & recommendations') as s:
                status=d['summary']['status']
                notify=status in ('High','Watch') or bool(drivers)
                action=' '.join(a['name']+' · '+a['action'] for a in drivers) or 'Check source mix and review the negative feedback.'
                if urgent:
                    action=f"{t or k} · {len(urgent)} potential high/critical issues. Review "+', '.join(sorted({x['category'] for x in urgent}))+'. '+(action if notify else '')
                notify=(notify or bool(urgent)) and count>0
                if notify:
                    with db() as c:
                        c.execute('insert or ignore into notices(job,summary) values(?,?)',(j,'Drift: '+status+' · '+action))
                s.update(rows=int(notify),action=action if notify else 'No warning triggered')
            with stage('Analytics dashboard') as s:
                s.update(rows=d['summary']['current'],sources=len(d['sources']),topics=len(d['topics']),end=str(d['end']))
            with db() as c:
                if k in ('github','apple','comments','hn'):
                    c.execute('delete from archive where job in (select id from jobs where kind=? and target=? order by id desc limit -1 offset 2)',(k,t))
                c.execute("update jobs set status='complete',raw=null where id=?",(j,))
        except Held:
            return
        except Exception as exc:
            logging.warning('Studio run %s failed (%s)',j,type(exc).__name__)
            msg=exc.detail if isinstance(exc,HTTPException) else str(exc)[:220] or type(exc).__name__
            if nlp.config('GITHUB_TOKEN'):
                msg=msg.replace(nlp.config('GITHUB_TOKEN'),'[redacted]')
            if steps: steps[-1]['error']=msg
            with db() as c:
                if k in ('github','apple','comments','hn'):
                    if 'HTTP 403' in msg or 'HTTP 429' in msg:
                        c.execute('update feeds set due=max(due,?) where kind=? and target=?',(time.time()+900,k,t))
                    elif steps and steps[0]['state']=='failed':
                        c.execute('update feeds set due=min(due,?) where kind=? and target=?',(time.time()+90,k,t))
                c.execute("update jobs set status='failed',steps=? where id=?",(json.dumps(steps),j))

    def loop(local):
        while not stop.wait(.4):
            try:
                with db() as c:
                    c.execute('begin immediate')
                    now=time.time()
                    for feed in c.execute('select * from feeds where due<=?',(now,)).fetchall():
                        if not c.execute("select 1 from jobs where kind=? and target=? and status in ('queued','running','paused')",(feed['kind'],feed['target'])).fetchone():
                            enqueue(c,feed['kind'],feed['target'])
                    c.execute('update feeds set due=?+seconds where due<=?',(now,now))
                    job=c.execute("""select * from jobs q where q.status='queued'
                        and (q.kind not in ('github','comments','hn','apple'))=?
                        and not exists(select 1 from jobs a where a.status='running'
                          and a.kind=q.kind and a.target=q.target)
                        order by q.id limit 1""",(local,)).fetchone()
                    if job:
                        c.execute("update jobs set status='running',steps='[]' where id=?",(job['id'],))
                if job: execute(job)
            except Exception:
                logging.exception('Studio worker')
                stop.wait(2)
    @asynccontextmanager
    async def lifespan(app):
        stop.clear()
        with db() as c:
            c.execute("update jobs set status='queued' where status='running'")
        workers=[threading.Thread(target=loop,args=(i==0,),daemon=True) for i in range(4)]
        for worker in workers:
            worker.start()
        def monitor():
            while not stop.is_set() and all(w.is_alive() for w in workers):
                heartbeat[0]=time.time()
                stop.wait(2)
        threading.Thread(target=monitor,daemon=True).start()
        try:
            yield
        finally:
            stop.set()
            for worker in workers:
                worker.join(3)
            heartbeat[0]=0
    app.router.lifespan_context=lifespan
    @app.get('/studio.{ext}')
    def asset(ext:str):
        if ext not in ('js','css'): raise HTTPException(404)
        return FileResponse(m.ROOT/('studio.'+ext))
