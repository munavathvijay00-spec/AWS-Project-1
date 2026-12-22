import React,{useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import './theme.css'
const names=['Data ingestion','Raw data storage','Data cleaning','Validation','Rejected records','Deduplication','NLP processing','Sentiment analysis','Topic extraction','Emotion detection','SQLite database','Sentiment drift','Root cause investigation','Alerts & recommendations','Analytics dashboard']
const methods=['Decode a feed or spreadsheet and group the incoming records by source.','Archive parsed rows in SQLite before normalization.','Normalize Unicode, null characters and repeated whitespace.','Require source, ISO timestamp and text. Ratings must be from 1 to 5.','Quarantine invalid rows and retain their original line numbers.','Match normalized source, product, time and text.','Tokenize English words for downstream analysis.','Configured local engine on new records. Inspect decision counts below.','Rank aspect keywords by frequency. Recurring terms are mined in the report.','Keyword estimate only. Unclear means no emotion term matched.','Commit records and emotion tags together.','Two adjacent seven-day windows, using Fisher’s exact test.','Potential drivers based on rising negative mentions. These associations do not establish causality.','Create an in-app warning with a suggested investigation.','Open the latest report for this selection.']
function Studio(){
 const [data,set]=useState({jobs:[],feeds:[]}),[selected,pick]=useState(null),[node,inspect]=useState(0),[kind,source]=useState('github'),[target,address]=useState(''),[seconds,schedule]=useState(300),[file,upload]=useState(null),[err,error]=useState('')
 const job=data.jobs.find(j=>j.id===selected)||data.jobs[0], feed=['apple','github','comments','hn'].includes(kind)
 useEffect(()=>{let stopped=false;async function tick(){
 try{const d=await api('studio');if(!stopped)set(d)}catch(e){error(e.message)}
 if(!stopped)setTimeout(tick,900)
 }tick();return()=>{stopped=true}},[])
 async function post(path,body){
 try{error('');let r=await api('studio/'+path,{method:'POST',body});if(r.id){pick(r.id);inspect(0);if(feed&&path.startsWith('run?'))followWorkspace()}set(await api('studio'))}catch(e){error(e.message)}}
 const [audit,lines]=useState([]),[tab,view]=useState('Pipeline')
 useEffect(()=>{lines([]);if(node===4&&job)api('audit/'+job.id).then(lines).catch(e=>error(e.message))},[job?.id,job?.status,node])
 const step=job?.steps[node]
 useEffect(()=>{const listener=e=>view(e.detail);window.addEventListener('panel',listener);return()=>window.removeEventListener('panel',listener)},[])
 return <div id="studio">
 {err&&<p role="alert" className="Negative">{err}</p>}
 {tab==='Run history'?<section><h2>Recent runs</h2>{!data.jobs.length&&'Your runs will appear here after your first import.'}{data.jobs.map(j=><article key={j.id} className="flex"><span className="grow">#{j.id} · {j.kind} {j.target} · {j.created} · {j.status}</span><button onClick={()=>{pick(j.id);inspect(0);go('Imports')}}>Inspect →</button></article>)}</section>:tab==='Alerts'?<section><h2>Investigation queue</h2>{!data.alerts?.length&&'No alerts yet.'}{data.alerts?.map(a=><article key={a.job}><small>#{a.job} · {a.kind} · {a.created}</small><p>{a.summary}</p><button onClick={async()=>{await api('resolve/'+a.job,{method:'POST'});set(await api('studio'))}}>{a.resolved?'Resolved · reopen':'Mark resolved'}</button></article>)}</section>:<>
 <section className="launch">
 <nav><select aria-label="Input" value={kind} onChange={e=>{source(e.target.value);address('')}}><option value="demo">Synthetic demo</option><option value="file">CSV / XLSX</option><option value="github">GitHub issues</option><option value="comments">GitHub issue and PR comments</option><option value="hn">Hacker News comments</option><option value="apple">App Store reviews</option></select>
 {feed&&<><input aria-label="Feed ID" value={target} onChange={e=>address(e.target.value)} placeholder={kind==='hn'?'Product keyword':['github','comments'].includes(kind)?'owner/repository':'us/123456789'}/><select aria-label="Sync interval" value={seconds} onChange={e=>schedule(Number(e.target.value))}><option value="90">Every 90 seconds</option><option value="300">Every 5 minutes</option><option value="900">Every 15 minutes</option><option value="3600">Hourly</option><option value="0">Once only</option></select></>}
 {kind==='file'&&<input type="file" accept=".csv,.xlsx" onChange={e=>upload(e.target.files[0])}/>}
 <button className="active" disabled={kind==='file'?!file:feed&&!target} onClick={()=>post('run?'+new URLSearchParams({kind:kind==='file'?file.name.split('.').pop().toLowerCase():kind,target:target.trim().replace(/^(https?:\/\/)?github\.com\//i,'').replace(/\/$/,'').replace(/\.git$/,''),seconds:feed?seconds:0}),kind==='file'?file:null)}>{feed&&seconds?'Start live sync':'Start import'} →</button></nav>
 <small>{kind==='demo'?'Demo records stay isolated.':'Writes directly to your workspace.'} {feed?'Up to three pages per check. Apple uses one. Schedules run while this server is awake.':''}</small>
 {data.feeds.map(f=><nav key={f.kind+f.target}>{f.kind} · {f.target} · Next {new Date(f.due*1000).toLocaleString()}<button onClick={()=>post('unsubscribe?'+new URLSearchParams({kind:f.kind,target:f.target}))}>Stop schedule</button></nav>)}
 </section>
 <div className="work"><aside><section><h2>Run status</h2>
 <nav><select aria-label="Run history" value={job?.id||''} onChange={e=>pick(+e.target.value)}>{!job&&<option>No runs yet</option>}{data.jobs.map(j=><option value={j.id} key={j.id}>#{j.id} · {j.kind} {j.target} · {j.status} · {j.created} UTC</option>)}</select>
 {job&&job.status!=='complete'&&<button onClick={()=>post(job.id+'/'+({paused:'resume',failed:'retry'}[job.status]||'pause'))}>{({paused:'Resume',failed:'Retry'}[job.status]||'Pause')}</button>}
 {job?.status==='complete'&&<button className="active" onClick={()=>openReport(job)}>View analysis ↓</button>}</nav>
 <progress max="15" value={job?.steps.filter(s=>s.state==='complete').length||0}/><small>{job?.steps.filter(s=>s.state==='complete').length||0} / 15 stages complete</small>
 <p className="Negative">{job?.steps.find(s=>s.error)?.error}</p></section>
 <section><select aria-label="Stage details" value={node} onChange={e=>inspect(+e.target.value)}>{names.map((name,i)=><option key={i} value={i}>{i+1} · {name}</option>)}</select><br/><small>STAGE {String(node+1).padStart(2,'0')}　 /　 {step?.state||'waiting'}</small><h2>{names[node]}</h2><p>{methods[node]}</p>
 {step&&Object.entries(step).filter(([k])=>!['name','state','error'].includes(k)).map(([k,v])=><div className="metric" key={k}><small>{k.replaceAll('_',' ')}</small><div>{v==null?'—':Array.isArray(v)?v.join(', ')||'None':typeof v==='object'?Object.entries(v).map(([a,b])=><div key={a}>{a} · {b}</div>):String(v)}</div></div>)}
 {node===4&&<div className="audit">{audit.map(r=><p key={r.line}>Line {r.line} · {r.reason}</p>)}</div>}</section>
 <section><h2>Input guide</h2><p>Combine sources in one file. Set source to Customer reviews, Social media or Support tickets. Include text and timestamp on every row.</p><a href="/example.csv">Mixed example CSV ↓</a></section></aside></div></>}
 </div>
}
createRoot(document.getElementById('studioRoot')).render(<Studio/>)
