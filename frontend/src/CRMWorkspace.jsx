import {useEffect,useMemo,useState} from 'react';
import {api} from './store/auth';
import Pagination from './Pagination';

const PAGE_SIZE=20;
const STAGES=['New','Contacted','Interested','Follow-up','Converted','Lost','Not Interested','On Hold'];
const SOURCES=['website','kiosk','whatsapp','phone','vto','social_media','physical_showroom'];

export default function CRMWorkspace(){
 const [tab,setTab]=useState('leads');
 const [leads,setLeads]=useState([]),[overdue,setOverdue]=useState([]),[logs,setLogs]=useState([]),[templates,setTemplates]=useState([]),[automations,setAutomations]=useState([]);
 const [query,setQuery]=useState(''),[page,setPage]=useState(1),[logPage,setLogPage]=useState(1),[followPage,setFollowPage]=useState(1),[templatePage,setTemplatePage]=useState(1);
 const [error,setError]=useState(''),[message,setMessage]=useState(''),[busy,setBusy]=useState(false),[saving,setSaving]=useState(false);
 const [lead,setLead]=useState({name:'',email:'',phone:'',source:'website',stage:'New',notes:''});
 const [template,setTemplate]=useState({code:'',name:'',channel:'email',subject:'',body:'',category:'transactional'});
 const [automation,setAutomation]=useState({name:'',trigger_event:'lead_created',template_id:'',delay_minutes:0,max_attempts:1,working_hours_only:true});
 async function load(){
  setBusy(true);setError('');
  const results=await Promise.allSettled([
   api.get('/crm/leads',{params:{limit:100,offset:0}}),
   api.get('/crm/follow-ups/overdue'),
   api.get('/crm/communications',{params:{limit:100,offset:0}}),
   api.get('/crm/templates'),
   api.get('/crm/automations')
  ]);
  const errors=[];
  if(results[0].status==='fulfilled')setLeads(results[0].value.data.items||[]);else errors.push('Leads');
  if(results[1].status==='fulfilled')setOverdue(results[1].value.data.items||[]);else errors.push('follow-ups');
  if(results[2].status==='fulfilled')setLogs(results[2].value.data.items||[]);else errors.push('communications');
  if(results[3].status==='fulfilled')setTemplates(results[3].value.data.items||[]);else errors.push('templates');
  if(results[4].status==='fulfilled')setAutomations(results[4].value.data.items||[]);else errors.push('automations');
  if(errors.length)setError('Unable to load: '+errors.join(', ')+'. Check your CRM permissions or refresh the page.');
  setBusy(false);
 }
 useEffect(()=>{load()},[]);
 const filtered=useMemo(()=>leads.filter(x=>[x.name,x.email,x.phone,x.source,x.stage].join(' ').toLowerCase().includes(query.toLowerCase())),[leads,query]);
 const shown=filtered.slice((page-1)*PAGE_SIZE,page*PAGE_SIZE);
 const shownLogs=logs.slice((logPage-1)*PAGE_SIZE,logPage*PAGE_SIZE);
 const shownFollowups=overdue.slice((followPage-1)*PAGE_SIZE,followPage*PAGE_SIZE);
 const shownTemplates=templates.slice((templatePage-1)*PAGE_SIZE,templatePage*PAGE_SIZE);
 async function createLead(e){
  e.preventDefault();setSaving(true);setError('');setMessage('');
  try{await api.post('/crm/leads',lead);setLead({name:'',email:'',phone:'',source:'website',stage:'New',notes:''});setMessage('Lead saved successfully.');await load()}
  catch(err){setError(err.response?.data?.detail||'Lead could not be saved. Please check the required fields and permissions.')}
  finally{setSaving(false)}
 }
 async function updateStage(id,value){
  setError('');try{await api.patch(`/crm/leads/${id}`,{stage:value});setMessage('Lead stage updated.');await load()}
  catch(err){setError(err.response?.data?.detail||'Unable to update lead stage.')}
 }
 async function createTemplate(e){
  e.preventDefault();setSaving(true);setError('');setMessage('');
  try{await api.post('/crm/templates',{...template,code:template.code.trim().toUpperCase(),name:template.name.trim(),body:template.body.trim()});setTemplate({code:'',name:'',channel:'email',subject:'',body:'',category:'transactional'});setMessage('Message template created.');await load()}
  catch(err){setError(err.response?.data?.detail||'Template could not be saved. Check that the template code is unique.')}
  finally{setSaving(false)}
 }
 async function createAutomation(e){
  e.preventDefault();setSaving(true);setError('');setMessage('');
  try{const {data}=await api.post('/crm/automations',{...automation,delay_minutes:Number(automation.delay_minutes),max_attempts:Number(automation.max_attempts)});setAutomation({name:'',trigger_event:'lead_created',template_id:'',delay_minutes:0,max_attempts:1,working_hours_only:true});setMessage('Automation saved as a draft. It requires approval before activation.');await load()}
  catch(err){setError(err.response?.data?.detail||'Automation could not be saved. Select a valid message template.')}
  finally{setSaving(false)}
 }
 return <section className="crm-workspace container-fluid py-3">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><h3 className="fw-bold mb-1">Customer CRM</h3><p className="text-muted mb-0">Leads, follow-ups, communication records, templates and approved automations</p></div>
   <button className="btn btn-outline-primary" onClick={load} disabled={busy}>{busy?'Refreshing…':'Refresh'}</button>
  </div>
  {error&&<div className="alert alert-warning" role="alert">{error}</div>}
  {message&&<div className="alert alert-success" role="status">{message}</div>}
  <div className="row g-3 mb-3">
   {[['Total leads',leads.length],['Overdue follow-ups',overdue.length],['Communication logs',logs.length],['Templates',templates.length]].map(([label,value])=><div className="col-6 col-xl-3" key={label}><div className="metric-card h-100"><div className="metric-title">{label}</div><div className="metric-value">{value}</div></div></div>)}
  </div>
  <div className="d-flex flex-wrap gap-2 mb-3" role="tablist" aria-label="CRM sections">
   {[['leads','Leads'],['followups','Follow-ups'],['communications','Communication log'],['templates','Templates'],['automations','Automations']].map(([value,label])=><button type="button" key={value} role="tab" aria-selected={tab===value} onClick={()=>setTab(value)} className={`btn btn-sm ${tab===value?'btn-primary':'btn-outline-primary'}`}>{label}</button>)}
  </div>
  {tab==='leads'&&<div className="row g-3">
   <div className="col-12 col-xl-4"><form className="panel-card h-100" onSubmit={createLead}>
    <h5 className="mb-3">Add lead</h5>
    <label className="form-label">Name</label><input className="form-control mb-2" required maxLength="180" value={lead.name} onChange={e=>setLead(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Email</label><input type="email" className="form-control mb-2" value={lead.email} onChange={e=>setLead(v=>({...v,email:e.target.value}))}/>
    <label className="form-label">Phone</label><input type="tel" className="form-control mb-2" value={lead.phone} onChange={e=>setLead(v=>({...v,phone:e.target.value}))}/>
    <label className="form-label">Source</label><select className="form-select mb-2" value={lead.source} onChange={e=>setLead(v=>({...v,source:e.target.value}))}>{SOURCES.map(x=><option key={x} value={x}>{x.replaceAll('_',' ')}</option>)}</select>
    <label className="form-label">Initial stage</label><select className="form-select mb-2" value={lead.stage} onChange={e=>setLead(v=>({...v,stage:e.target.value}))}>{STAGES.map(x=><option key={x}>{x}</option>)}</select>
    <label className="form-label">Notes</label><textarea className="form-control mb-3" rows="3" value={lead.notes} onChange={e=>setLead(v=>({...v,notes:e.target.value}))}/>
    <button className="btn btn-primary w-100" disabled={saving}>{saving?'Saving lead…':'Save lead'}</button>
   </form></div>
   <div className="col-12 col-xl-8"><div className="panel-card h-100">
    <div className="d-flex flex-wrap gap-2 justify-content-between align-items-center mb-3"><h5 className="mb-0">Lead register</h5><input className="form-control" style={{maxWidth:300}} placeholder="Search name, email, phone or stage" value={query} onChange={e=>{setQuery(e.target.value);setPage(1)}}/></div>
    <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Lead</th><th>Source</th><th>Stage</th><th>Assigned to</th><th>Created</th></tr></thead><tbody>
     {shown.map(x=><tr key={x.id}><td><b>{x.name}</b><small className="d-block text-muted">{x.email||x.phone||'—'}</small></td><td>{x.source?.replaceAll('_',' ')}</td><td><select className="form-select form-select-sm" value={x.stage} onChange={e=>updateStage(x.id,e.target.value)}>{STAGES.map(s=><option key={s}>{s}</option>)}</select></td><td>{x.assigned_to||'—'}</td><td>{x.created_at?new Date(x.created_at).toLocaleDateString('en-IN'):'—'}</td></tr>)}
     {!shown.length&&<tr><td colSpan="5" className="text-center text-muted py-4">{busy?'Loading leads…':'No leads match this search.'}</td></tr>}
    </tbody></table></div><Pagination page={page} pageSize={PAGE_SIZE} total={filtered.length} onPageChange={setPage} label="leads"/>
   </div></div>
  </div>}
  {tab==='followups'&&<div className="panel-card"><h5>Overdue follow-ups</h5><div className="table-responsive"><table className="table align-middle"><thead><tr><th>Lead</th><th>Contact</th><th>Stage</th><th>Due date</th><th>Notes</th></tr></thead><tbody>{shownFollowups.map(x=><tr key={x.id}><td>{x.name}</td><td>{x.phone||x.email||'—'}</td><td>{x.stage}</td><td>{x.next_followup_at?new Date(x.next_followup_at).toLocaleString('en-IN'):'—'}</td><td>{x.notes||'—'}</td></tr>)}{!shownFollowups.length&&<tr><td colSpan="5" className="text-center text-muted py-4">No overdue follow-ups.</td></tr>}</tbody></table></div><Pagination page={followPage} pageSize={PAGE_SIZE} total={overdue.length} onPageChange={setFollowPage} label="follow-ups"/></div>}
  {tab==='communications'&&<div className="panel-card"><h5>Communication history</h5><div className="table-responsive"><table className="table align-middle"><thead><tr><th>Channel</th><th>Recipient</th><th>Subject</th><th>Status</th><th>Created</th><th>Sent</th></tr></thead><tbody>{shownLogs.map(x=><tr key={x.id}><td>{x.channel}</td><td>{x.recipient}</td><td>{x.subject||'—'}</td><td>{x.status}</td><td>{x.created_at?new Date(x.created_at).toLocaleString('en-IN'):'—'}</td><td>{x.sent_at?new Date(x.sent_at).toLocaleString('en-IN'):'—'}</td></tr>)}{!shownLogs.length&&<tr><td colSpan="6" className="text-center text-muted py-4">No communication logs found.</td></tr>}</tbody></table></div><Pagination page={logPage} pageSize={PAGE_SIZE} total={logs.length} onPageChange={setLogPage} label="communications"/></div>}
  {tab==='templates'&&<div className="row g-3">
   <div className="col-12 col-xl-5"><form className="panel-card h-100" onSubmit={createTemplate}><h5 className="mb-3">Create message template</h5>
    <label className="form-label">Template code</label><input className="form-control mb-2" required maxLength="80" value={template.code} onChange={e=>setTemplate(v=>({...v,code:e.target.value.toUpperCase().replace(/[^A-Z0-9_]/g,'_')}))} placeholder="WELCOME_CUSTOMER"/>
    <label className="form-label">Template name</label><input className="form-control mb-2" required value={template.name} onChange={e=>setTemplate(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Channel</label><select className="form-select mb-2" value={template.channel} onChange={e=>setTemplate(v=>({...v,channel:e.target.value}))}><option value="email">Email</option><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option></select>
    {template.channel==='email'&&<><label className="form-label">Email subject</label><input className="form-control mb-2" value={template.subject} onChange={e=>setTemplate(v=>({...v,subject:e.target.value}))}/></>}
    <label className="form-label">Category</label><select className="form-select mb-2" value={template.category} onChange={e=>setTemplate(v=>({...v,category:e.target.value}))}><option value="transactional">Transactional</option><option value="marketing">Marketing</option></select>
    <label className="form-label">Message body</label><textarea className="form-control mb-3" rows="6" required value={template.body} onChange={e=>setTemplate(v=>({...v,body:e.target.value}))} placeholder="Use approved placeholders supported by your messaging workflow."/>
    <button className="btn btn-primary w-100" disabled={saving}>{saving?'Saving template…':'Save template'}</button>
   </form></div>
   <div className="col-12 col-xl-7"><div className="panel-card h-100"><h5>Saved templates</h5>{shownTemplates.map(x=><article className="border rounded-3 p-3 mb-2" key={x.id}><div className="d-flex justify-content-between flex-wrap gap-2"><b>{x.name}</b><span className="badge text-bg-light">{x.channel}</span></div><small className="text-muted">{x.code} · {x.category}</small>{x.subject&&<div className="small mt-2"><b>Subject:</b> {x.subject}</div>}<p className="mb-0 mt-2" style={{whiteSpace:'pre-wrap'}}>{x.body}</p></article>)}{!shownTemplates.length&&<p className="text-muted">No templates configured yet.</p>}<Pagination page={templatePage} pageSize={PAGE_SIZE} total={templates.length} onPageChange={setTemplatePage} label="templates"/></div></div>
  </div>}
  {tab==='automations'&&<div className="row g-3">
   <div className="col-12 col-xl-5"><form className="panel-card h-100" onSubmit={createAutomation}><h5 className="mb-3">Create automation draft</h5>
    <label className="form-label">Automation name</label><input className="form-control mb-2" required value={automation.name} onChange={e=>setAutomation(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Trigger event</label><select className="form-select mb-2" value={automation.trigger_event} onChange={e=>setAutomation(v=>({...v,trigger_event:e.target.value}))}>{['lead_created','lead_stage_changed','order_placed','order_delivered','tryon_completed','followup_due'].map(x=><option key={x}>{x}</option>)}</select>
    <label className="form-label">Message template</label><select className="form-select mb-2" required value={automation.template_id} onChange={e=>setAutomation(v=>({...v,template_id:e.target.value}))}><option value="">Select a template</option>{templates.map(x=><option key={x.id} value={x.id}>{x.name} · {x.channel}</option>)}</select>
    <div className="row g-2"><div className="col-6"><label className="form-label">Delay (minutes)</label><input className="form-control" type="number" min="0" value={automation.delay_minutes} onChange={e=>setAutomation(v=>({...v,delay_minutes:e.target.value}))}/></div><div className="col-6"><label className="form-label">Maximum attempts</label><input className="form-control" type="number" min="1" max="10" value={automation.max_attempts} onChange={e=>setAutomation(v=>({...v,max_attempts:e.target.value}))}/></div></div>
    <label className="form-check mt-3 mb-3"><input className="form-check-input" type="checkbox" checked={automation.working_hours_only} onChange={e=>setAutomation(v=>({...v,working_hours_only:e.target.checked}))}/> <span className="form-check-label">Send during working hours only</span></label>
    <button className="btn btn-primary w-100" disabled={saving||!templates.length}>{saving?'Saving draft…':'Create draft for approval'}</button>
    <small className="d-block text-muted mt-2">Automations are saved inactive and require approval before activation.</small>
   </form></div>
   <div className="col-12 col-xl-7"><div className="panel-card h-100"><h5>Automation rules</h5><div className="table-responsive"><table className="table"><thead><tr><th>Name</th><th>Trigger</th><th>Channel</th><th>Status</th></tr></thead><tbody>{automations.map(x=><tr key={x.id}><td>{x.name}</td><td>{x.trigger_event}</td><td>{x.channel}</td><td>{x.is_active?'Active':x.requires_approval?'Pending approval':'Draft'}</td></tr>)}{!automations.length&&<tr><td colSpan="4" className="text-center text-muted py-4">No automation rules defined.</td></tr>}</tbody></table></div></div></div>
  </div>}
 </section>;
}
