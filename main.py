import triage
import json
from collections import Counter
import csv, io, os, sqlite3, zipfile
from contextlib import closing
from datetime import datetime, timezone, date, timedelta
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from openpyxl import load_workbook
from pydantic import field_validator, BaseModel, Field, ConfigDict, ValidationError
from insights import analyze, cached_aspects
from engine import classify, compare

ROOT = Path(__file__).parent
DB = os.getenv('PULSE_DB',str(ROOT/'pulse.sqlite3'))
app = FastAPI(title='PulseLens')
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1','testserver'])

@app.middleware("http")
async def same_origin(request, call_next):
    if request.method == "POST" and request.headers.get("origin") not in (None, str(request.base_url).rstrip("/")):
        return JSONResponse({"detail":"Use the local dashboard"},403)
    return await call_next(request)

store = None
if os.getenv("PULSE_DYNAMO_TABLE"):
    import boto3
    from dynamo_store import Store
    store = Store(boto3.resource("dynamodb").Table(os.environ["PULSE_DYNAMO_TABLE"]))

def connect():
    if store is not None:
        return store.connect()
    db = sqlite3.connect(DB,timeout=8)
    db.row_factory = sqlite3.Row
    return db

with closing(connect()) as db:
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP,
      demo INTEGER, origin TEXT, details TEXT);
    CREATE TABLE IF NOT EXISTS feedback(
      id INTEGER PRIMARY KEY, demo INTEGER NOT NULL, source TEXT NOT NULL,
      product TEXT NOT NULL, timestamp TEXT NOT NULL, text TEXT NOT NULL,
      rating INTEGER CHECK(rating between 1 and 5), topic TEXT NOT NULL,
      score REAL NOT NULL, label TEXT NOT NULL,
      UNIQUE(demo,source,product,timestamp,text));
    CREATE INDEX IF NOT EXISTS timeline ON feedback(demo,timestamp);
    CREATE INDEX IF NOT EXISTS channel ON feedback(demo,source,timestamp);
    """)

class Feedback(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    source: str = Field(min_length=1,max_length=80)
    product: str = Field(default='General',min_length=1,max_length=100)
    text: str = Field(min_length=1,max_length=4000)
    timestamp: datetime
    rating: int|None = Field(default=None,ge=1,le=5)

    @field_validator("timestamp", mode="before")
    @classmethod
    def iso_date(cls, value):
        if isinstance(value, date):
            return value
        if not isinstance(value,str) or len(value)<10 or value[4]!="-" or value[7]!="-":
            raise ValueError("Use YYYY-MM-DD or an ISO timestamp")
        return value

def ingest(records,demo=False,origin="Manual / API",preview=False):
    values=[]
    for i,data in enumerate(records,2):
        if i>5001:
            raise HTTPException(413,'Maximum 5,000 rows per import')
        try:
            f = data if isinstance(data,Feedback) else Feedback(**data)
            dt = f.timestamp
            dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            if not 1900<=dt.year<=2100:
                raise ValueError('date outside supported range')
            values.append((int(demo),f.source,f.product,dt.isoformat(),f.text,f.rating,*predict_fields(f.text)))
        except ValidationError as e:
            err=e.errors()[0]
            raise HTTPException(422,f"Row {i}, {err['loc'][0]} — {err['msg']}")
        except (ValueError,OverflowError):
            raise HTTPException(422,f'Row {i} has invalid date')
    if not values:
        raise HTTPException(422,'No records found')
    with closing(connect()) as db, db:
        inserted=db.executemany("""INSERT INTO feedback(demo,source,product,timestamp,text,rating,topic,score,label)
            VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(demo,source,product,timestamp,text) DO NOTHING""",values)
        result=dict(inserted=inserted.rowcount,duplicates=len(values)-inserted.rowcount,
                    total=len(values),sources=dict(Counter(v[1] for v in values)),
                    labels=dict(Counter(v[-1] for v in values)),
                    first=min(v[3][:10] for v in values),last=max(v[3][:10] for v in values))
        if preview:
            db.rollback()
        else:
            db.execute('INSERT INTO runs(demo,origin,details) VALUES(?,?,?)',
                       (demo,origin,json.dumps(result)))
        return result

@app.get('/api/runs')
def history(demo:bool=False):
    with closing(connect()) as db:
        return [dict(id=r['id'],created=r['created'],origin=r['origin'],**json.loads(r['details']))
                for r in db.execute('SELECT * FROM runs WHERE demo=? ORDER BY id DESC LIMIT 20',(demo,))]

@app.get('/template.csv')
def template():
    return FileResponse(ROOT/'template.csv',filename='template.csv')

def parse_file(raw,kind,demo,origin,preview,decode=False):
    book=None
    try:
        if kind=='csv':
            rows=csv.reader(io.StringIO(raw.decode('utf-8-sig')),strict=True)
        elif kind=='xlsx':
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if sum(a.file_size for a in z.infolist())>20_000_000:
                    raise HTTPException(413,'Expanded workbook exceeds 20 MB')
            book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
            rows=book.worksheets[0].values
        else:
            raise HTTPException(415,'Select CSV or XLSX')
        keys=[str(k).lower().strip() for k in next(rows)]
        aliases={'review':'text','review text':'text','comment':'text','feedback':'text',
                 'created_at':'timestamp','date':'timestamp','review submit date and time':'timestamp',
                 'channel':'source','platform':'source','star rating':'rating','package name':'product'}
        original=set(keys)
        keys=[aliases[k] if k in aliases and aliases[k] not in original else k for k in keys]
        if len(set(keys))!=len(keys) or not {'source','text','timestamp'}<=set(keys):
            raise HTTPException(422,'Use unique headers including source, text and timestamp')
        def records():
            for number,row in enumerate(rows,2):
                if len(row)!=len(keys):
                    raise HTTPException(422,f'Row {number} width differs from header')
                yield {k:v for k,v in zip(keys,row) if v not in ('',None)}
        if decode:
            import itertools
            return list(itertools.islice(records(),5001))
        return ingest(records(),demo,origin,preview)
    except (HTTPException,sqlite3.Error):
        raise
    except Exception as e:
        raise HTTPException(422,'Cannot read file. Check UTF-8 CSV or XLSX format') from e
    finally:
        if book: book.close()

def parse(raw,kind,demo=False,preview=False,origin=None):
    origin=origin or ('Synthetic demo' if demo else kind.upper()[:12])
    try:
        if len(raw)>5_000_000:
            raise HTTPException(413,'Maximum upload is 5 MB')
        return parse_file(raw,kind,demo,origin,preview)
    except HTTPException as exc:
        with closing(connect()) as db, db:
            db.execute('INSERT INTO runs(demo,origin,details) VALUES(?,?,?)',
                       (demo,origin,json.dumps(dict(error=exc.detail))))
        raise

@app.exception_handler(sqlite3.OperationalError)
async def unavailable(request,exc):
    return JSONResponse({'detail':'Database unavailable. Check disk space and retry.'},503)

@app.get('/')
def home():
    return FileResponse(ROOT/'index.html')

@app.post('/api/feedback')
def add(item: Feedback):
    return ingest([item])

@app.post('/api/import')
async def upload(request: Request,kind:str,preview:bool=False):
    body=bytearray()
    async for part in request.stream():
        if len(body)+len(part)>5_000_000:
            raise HTTPException(413,'Maximum upload is 5 MB')
        body.extend(part)
    return await run_in_threadpool(parse,body,kind,False,preview)

@app.post('/api/demo')
def demo():
    return parse((ROOT/'demo.csv').read_bytes(),'csv',True)

@app.get('/api/report')
def report(demo:bool=False,source:str='',product:str='',end:date|None=None,
           days:int=Query(7,ge=1,le=90),q:str='',topic:str='',deep:bool=False,page:int=Query(0,ge=0,le=1000000)):
    with closing(connect()) as db:
        db.execute('BEGIN')
        options=db.execute('select distinct source,product from feedback where demo=? order by source',(demo,)).fetchall()
        where='demo=?'
        args=[demo]
        for key,val in [('source',source),('product',product)]:
            if val:
                where+=' AND '+key+'=?'
                args.append(val)
        latest=db.execute('select max(timestamp) from feedback where '+where,args).fetchone()[0]
        end=end or (date.fromisoformat(latest[:10]) if latest else date.today())
        if not 1900<=end.year<=2100:
            raise HTTPException(422,'Choose a year from 1900 to 2100')
        stop=end+timedelta(days=1)
        mid=stop-timedelta(days=days)
        start=mid-timedelta(days=days)
        where+=' AND timestamp>=? AND timestamp<?'
        args.extend([str(start),str(stop)])
        rows=db.execute('''select substr(timestamp,1,10) day,timestamp>=? recent,
            source,topic,label,count(*) n from feedback where '''+where+
            ' group by day,source,topic,label order by day',[str(mid),*args]).fetchall()
        def groups(key):
            buckets={}
            for r in rows:
                buckets.setdefault(r[key],[]).append(r)
            return [dict(name=k,**compare(v)) for k,v in buckets.items()]
        windows=[]
        if deep:
            for lo,hi in [(start,mid),(mid,stop)]:
                windows.append(db.execute('select id,text,source,label,timestamp from feedback where '+where+
                    ' and timestamp>=? and timestamp<? order by timestamp desc,id desc limit 1000',
                    [*args,str(lo),str(hi)]).fetchall())
        # Explorer filters leave the statistical comparison unchanged.
        where+=' and instr(lower(text),lower(?))>0'
        args.append(q)
        if topic:
            where+=' and topic=?'
            args.append(topic)
        items=db.execute('select *, (select emotion from feelings where review=feedback.id) emotion from feedback where '+where+
                         ' order by timestamp desc,id desc limit 21 offset ?',args+[page*20]).fetchall()
        db.commit()
        return dict(insights=analyze(windows) if deep else None,summary=compare(rows),sources=groups('source'),topics=groups('topic'),
            available=sorted({r[0] for r in options}),products=sorted({r[1] for r in options}),
            start=start,mid=mid,end=end,series=[dict(r) for r in rows],
            feedback=[dict(r,triage=triage.assess(r["text"]),aspects=cached_aspects(triage.clean(r["text"]))) for r in items[:20]],more=len(items)>20)

@app.get('/api/second-opinion/{record_id}')
def second_opinion(record_id:int,demo:bool=False):
    from insights import secondary
    with closing(connect()) as db:
        row=db.execute('select text from feedback where id=? and demo=?',(record_id,demo)).fetchone()
    if not row:
        raise HTTPException(404,'Review unavailable')
    try:
        return secondary(row['text'])
    except (ImportError,OSError,ValueError,RuntimeError) as exc:
        raise HTTPException(503,'Local RoBERTa unavailable. See optional setup in README.') from exc

from studio import install
import sys
install(sys.modules[__name__])
if store is not None:
    store.restore()

@app.get('/example.csv')
def example():
    return FileResponse(ROOT/'example.csv',filename='example.csv')

import nlp
class Probe(BaseModel):
    text:str=Field(min_length=1,max_length=4000)

@app.get('/api/nlp')
def status_nlp():
    return nlp.status()

@app.post('/api/nlp')
def analyze_text(item:Probe):
    try:
        return dict(triage=triage.assess(item.text),**nlp.inspect_text(triage.clean(item.text)),aspects=cached_aspects(item.text))
    except Exception as exc:
        raise HTTPException(503,'Model failed to load. Check .env or run bash enable-model.sh.') from exc

def predict_fields(text):
    topic=classify(text)[0]
    pred=nlp.run([text])[0]
    return topic,pred['score'],pred['label']
