import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {AlertCircle,ArrowLeft,CheckCircle2,MessageCircle,Plus,RefreshCw,Send,ShieldCheck} from 'lucide-react';

const statuses=['open','in_progress','waiting_customer','resolved','closed'];
const priorities=['low','normal','high','urgent'];
export default function IssueTracker({admin=false}){
 const [issues,setIssues]=useState([]),[selected,setSelected]=useState(null),[detail,setDetail]=useState(null),[loading,setLoading]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[internal,setInternal]=useState(false),[showCreate,setShowCreate]=useState(false);
 const [form,setForm]=useState({subject:'',category:'general',order_id:'',description:''});
 async function load(){
  setLoading(true);setError('');
  try{const {data}=await api.get(admin?'/commerce/admin/issues':'/commerce/issues');setIssues(admin?(data.items||[]):(data||[]));if(selected&&!(admin?(data.items||[]):(data||[])).some(x=>x.id===selected))setSelected(null)}
  catch(e){setError(e.response?.data?.detail||'Unable to load issues')}
  finally{setLoading(false)}
 }
 async function openIssue(issue){
  setSelected(issue.id);setError('');
  try{const {data}=await api.get((admin?'/commerce/admin/issues/':'/commerce/issues/')+issue.id);setDetail(data)}
  catch(e){setError(e.response?.data?.detail||'Unable to load issue details')}
 }
 useEffect(()=>{load()},[admin]);
 async function createIssue(e){
  e.preventDefault();setError('');
  try{
   const payload={...form,order_id:form.order_id||null};
   const {data}=await api.post('/commerce/issues',payload);
   setShowCreate(false);setForm({subject:'',category:'general',order_id:'',description:''});
   await load();await openIssue(data);
  }catch(e){setError(e.response?.data?.detail||'Unable to create issue')}
 }
 async function sendMessage(e){
  e.preventDefault();if(!selected||!message.trim())return;
  try{
   if(admin){
    await api.post('/commerce/admin/issues/'+selected+'/messages',{message},{params:{internal}});
   }else await api.post('/commerce/issues/'+selected+'/messages',{message});
   setMessage('');await openIssue({id:selected});
  }catch(e){setError(e.response?.data?.detail||'Unable to send message')}
 }
 async function updateIssue(patch){
  if(!selected)return;
  try{await api.patch('/commerce/admin/issues/'+selected,patch);await load();await openIssue({id:selected})}
  catch(e){setError(e.response?.data?.detail||'Unable to update issue')}
 }
 return <section className="panel-card mm-issue-workspace">
  <div className="d-flex align-items-start justify-content-between flex-wrap gap-3 mb-3">
   <div className="d-flex align-items-start gap-2"><a href="/dashboard" className="btn btn-outline-primary btn-sm d-inline-flex align-items-center justify-content-center" aria-label="Back to dashboard" title="Back to dashboard"><ArrowLeft size={17}/></a><div><span className="eyebrow">CUSTOMER SUPPORT</span><h5 className="mb-1">{admin?'Issues tracker':'My support requests'}</h5><p className="text-muted small mb-0">{admin?'Review customer and retailer issues, manage priority and respond.':'Raise an issue, follow replies and track resolution.'}</p></div></div>
   <div className="d-flex gap-2"><button className="btn btn-outline-primary btn-sm" onClick={load} disabled={loading}><RefreshCw size={14}/> Refresh</button>{!admin&&<button className="btn btn-primary btn-sm" onClick={()=>setShowCreate(!showCreate)}><Plus size={14}/> New issue</button>}</div>
  </div>
  {error&&<div className="alert alert-danger py-2 d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
  {showCreate&&<form className="border rounded-3 p-3 mb-3 bg-light" onSubmit={createIssue}>
   <h6>Report an issue</h6><div className="row g-2"><div className="col-md-6"><label className="form-label small">Subject</label><input className="form-control" minLength="4" maxLength="180" value={form.subject} onChange={e=>setForm(f=>({...f,subject:e.target.value}))} required/></div>
    <div className="col-md-3"><label className="form-label small">Category</label><select className="form-select" value={form.category} onChange={e=>setForm(f=>({...f,category:e.target.value}))}>{['general','order','delivery','payment','product','return_refund','tryon','technical'].map(x=><option key={x} value={x}>{x.replaceAll('_',' ')}</option>)}</select></div>
    <div className="col-md-3"><label className="form-label small">Related order ID (optional)</label><input className="form-control" value={form.order_id} onChange={e=>setForm(f=>({...f,order_id:e.target.value}))}/></div>
    <div className="col-12"><label className="form-label small">Description</label><textarea className="form-control" minLength="10" maxLength="5000" rows="3" value={form.description} onChange={e=>setForm(f=>({...f,description:e.target.value}))} required/></div>
   </div><div className="d-flex justify-content-end gap-2 mt-3"><button type="button" className="btn btn-light" onClick={()=>setShowCreate(false)}>Cancel</button><button className="btn btn-primary">Submit issue</button></div>
  </form>}
  <div className="row g-3">
   <div className={selected?'col-lg-5':'col-12'}><div className="list-group list-group-flush border rounded-3 overflow-hidden">
    {issues.map(issue=><button key={issue.id} type="button" className={'list-group-item list-group-item-action text-start '+(selected===issue.id?'active':'')} onClick={()=>openIssue(issue)}>
     <div className="d-flex justify-content-between gap-2"><b>{issue.issue_number}</b><span className="small">{issue.status.replaceAll('_',' ')}</span></div><span className="d-block">{issue.subject}</span><small className="opacity-75">{issue.customer?.name||'My issue'} · {new Date(issue.updated_at).toLocaleString('en-IN')}</small>
    </button>)}
    {!issues.length&&<div className="text-center text-muted p-4">{loading?'Loading…':'No issues yet.'}</div>}
   </div></div>
   {selected&&<div className="col-lg-7"><div className="border rounded-3 p-3">
    {detail?<><div className="d-flex justify-content-between flex-wrap gap-2"><div><span className="text-muted small">{detail.issue_number}</span><h6 className="mb-1">{detail.subject}</h6><small className="text-muted">{detail.customer?.name} · {detail.customer?.email} · {detail.customer?.phone}</small></div><span className="badge text-bg-light">{detail.status}</span></div>
     <p className="mt-3 mb-2">{detail.description}</p>
     {admin&&<div className="row g-2 my-2"><div className="col-md-6"><label className="form-label small">Status</label><select className="form-select form-select-sm" value={detail.status} onChange={e=>updateIssue({status:e.target.value})}>{statuses.map(x=><option key={x}>{x}</option>)}</select></div><div className="col-md-6"><label className="form-label small">Priority</label><select className="form-select form-select-sm" value={detail.priority} onChange={e=>updateIssue({priority:e.target.value})}>{priorities.map(x=><option key={x}>{x}</option>)}</select></div></div>}
     <div className="mm-issue-messages">{(detail.messages||[]).map(m=><article key={m.id} className="border rounded-3 p-2 mb-2"><div className="d-flex justify-content-between gap-2"><b className="small">{m.sender_name||m.sender||'Support'}</b><small className="text-muted">{new Date(m.created_at).toLocaleString('en-IN')}</small></div><p className="mb-1">{m.message}</p>{m.is_internal&&<span className="badge text-bg-warning">Internal note</span>}</article>)}</div>
     {detail.status!=='closed'&&detail.status!=='resolved'&&<form onSubmit={sendMessage} className="mt-3"><textarea className="form-control" rows="2" placeholder={admin?'Reply to customer or add an internal note…':'Add a reply…'} value={message} onChange={e=>setMessage(e.target.value)} required/><div className="d-flex justify-content-between align-items-center mt-2">{admin&&<label className="small d-flex gap-2 align-items-center"><input type="checkbox" checked={internal} onChange={e=>setInternal(e.target.checked)}/> Internal note</label>}<button className="btn btn-primary btn-sm ms-auto"><Send size={14}/> Send</button></div></form>}
    </>:<div className="text-center text-muted p-5">Loading issue details…</div>}
   </div></div>}
  </div>
 </section>
}
