import {useEffect,useState} from 'react';
import {api} from './store/auth';
import Pagination from './Pagination';

const STAGES=['New','Contacted','Interested','Follow-up','Converted','Lost','Not Interested','On Hold'];
const SOURCES=['website','kiosk','whatsapp','phone','vto','social_media','physical_showroom'];

function localDateTime(value){
 if(!value)return '';
 const d=new Date(value);
 if(Number.isNaN(d.getTime()))return '';
 return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
}

export default function CRMWorkspace(){
 const [tab,setTab]=useState('leads');
 const [leads,setLeads]=useState([]);
 const [overdue,setOverdue]=useState([]);
 const [logs,setLogs]=useState([]);
 const [templates,setTemplates]=useState([]);
 const [automations,setAutomations]=useState([]);
 const [q,setQ]=useState('');
 const [leadPage,setLeadPage]=useState(1),[logPage,setLogPage]=useState(1),[followPage,setFollowPage]=useState(1),[templatePage,setTemplatePage]=useState(1),[automationPage,setAutomationPage]=useState(1);
 const [pageSize,setPageSize]=useState(20);
 const [error,setError]=useState(''),[success,setSuccess]=useState(''),[loading,setLoading]=useState(false),[saving,setSaving]=useState(false);
 const [form,setForm]=useState({name:'',email:'',phone:'',source:'website',stage:'New',notes:'',next_followup:''});
 const [followupDraft,setFollowupDraft]=useState({});
 const [templateForm,setTemplateForm]=useState({code:'',name:'',channel:'email',subject:'',body:'',category:'transactional'});
 const [automationForm,setAutomationForm]=useState({name:'',trigger_event:'lead_created',template_id:'',delay_minutes:0,max_attempts:1,working_hours_only:true,stop_condition:''});

 async function load(){
  setLoading(true);
  setError('');
  const tasks=await Promise.allSettled([
   api.get('/crm/leads',{params:{limit:100,offset:0,q:q||undefined}}),
   api.get('/crm/follow-ups/overdue'),
   api.get('/crm/communications',{params:{limit:100,offset:0}}),
   api.get('/crm/templates'),
   api.get('/crm/automations')
  ]);
  const labels=['leads','follow-ups','communications','templates','automations'];
  const failures=[];
  if(tasks[0].status==='fulfilled')setLeads(tasks[0].value.data.items||[]);else failures.push(labels[0]);
  if(tasks[1].status==='fulfilled')setOverdue(tasks[1].value.data.items||[]);else failures.push(labels[1]);
  if(tasks[2].status==='fulfilled')setLogs(tasks[2].value.data.items||[]);else failures.push(labels[2]);
  if(tasks[3].status==='fulfilled')setTemplates(tasks[3].value.data.items||[]);else failures.push(labels[3]);
  if(tasks[4].status==='fulfilled')setAutomations(tasks[4].value.data.items||[]);else failures.push(labels[4]);
  if(failures.length)setError('Some CRM sections could not be loaded: '+failures.join(', ')+'. Check your account permissions and refresh.');
  setLoading(false);
 }
 useEffect(()=>{load()},[]);
 useEffect(()=>{
  if(success!=='Lead stage updated.')return;
  const timer=window.setTimeout(()=>setSuccess(current=>current==='Lead stage updated.'?'':current),5000);
  return()=>window.clearTimeout(timer);
 },[success]);
 async function createLead(e){
  e.preventDefault();setSaving(true);setError('');setSuccess('');
  try{
   const payload={...form,name:form.name.trim(),email:form.email.trim()||null,phone:form.phone.trim()||null,notes:form.notes.trim()||null,next_followup_at:form.next_followup?new Date(form.next_followup).toISOString():null};
   await api.post('/crm/leads',payload);
   setForm({name:'',email:'',phone:'',source:'website',stage:'New',notes:'',next_followup:''});
   setLeadPage(1);setSuccess('Lead saved successfully.');
   const [a,b]=await Promise.allSettled([api.get('/crm/leads',{params:{limit:100,offset:0,q:q||undefined}}),api.get('/crm/follow-ups/overdue')]);
   if(a.status==='fulfilled')setLeads(a.value.data.items||[]);
   if(b.status==='fulfilled')setOverdue(b.value.data.items||[]);
  }catch(e){setError(e.response?.data?.detail||e.message||'Lead could not be saved.');}
  finally{setSaving(false);}
 }
 async function updateStage(id,value){
  setError('');setSuccess('');
  try{await api.patch('/crm/leads/'+id,{stage:value});setSuccess('Lead stage updated.');await load();}
  catch(e){setError(e.response?.data?.detail||'Unable to update lead stage.');}
 }
 async function saveFollowup(lead){
  const value=followupDraft[lead.id]??localDateTime(lead.next_followup_at);
  setError('');setSuccess('');
  try{await api.patch('/crm/leads/'+lead.id,{next_followup_at:value?new Date(value).toISOString():null});setSuccess('Follow-up schedule saved.');await load();}
  catch(e){setError(e.response?.data?.detail||'Unable to save follow-up.');}
 }
 async function completeFollowup(lead){
  try{await api.patch('/crm/leads/'+lead.id,{stage:'Contacted',next_followup_at:null});setSuccess('Follow-up marked as contacted.');await load();}
  catch(e){setError(e.response?.data?.detail||'Unable to update follow-up.');}
 }
 async function createTemplate(e){
  e.preventDefault();setSaving(true);setError('');setSuccess('');
  try{
   const payload={...templateForm,code:templateForm.code.trim().toUpperCase(),name:templateForm.name.trim(),subject:templateForm.subject.trim()||null,body:templateForm.body.trim()};
   await api.post('/crm/templates',payload);
   setTemplateForm({code:'',name:'',channel:'email',subject:'',body:'',category:'transactional'});
   setSuccess('Communication template saved.');await load();
  }catch(e){setError(e.response?.data?.detail||'Unable to save communication template.');}
  finally{setSaving(false);}
 }
 async function createAutomation(e){
  e.preventDefault();setSaving(true);setError('');setSuccess('');
  try{
   await api.post('/crm/automations',{...automationForm,delay_minutes:Number(automationForm.delay_minutes),max_attempts:Number(automationForm.max_attempts)});
   setAutomationForm(v=>({...v,name:'',template_id:'',delay_minutes:0,max_attempts:1,stop_condition:''}));
   setSuccess('Automation draft created. It remains inactive until approved and an automation dispatcher is enabled.');await load();
  }catch(e){setError(e.response?.data?.detail||'Unable to create automation draft.');}
  finally{setSaving(false);}
 }
 const filtered=leads.filter(x=>[x.name,x.email,x.phone,x.sku].join(' ').toLowerCase().includes(q.toLowerCase()));
 const shown=filtered.slice((leadPage-1)*pageSize,leadPage*pageSize);
 const shownLogs=logs.slice((logPage-1)*pageSize,logPage*pageSize);
 const shownFollowups=overdue.slice((followPage-1)*pageSize,followPage*pageSize);
 const shownTemplates=templates.slice((templatePage-1)*pageSize,templatePage*pageSize);
 const shownAutomations=automations.slice((automationPage-1)*pageSize,automationPage*pageSize);

 return <section className="crm-workspace container-fluid py-3">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><h3 className="fw-bold mb-1">Customer CRM</h3><p className="text-muted mb-0">Manage leads, follow-ups, communication templates and customer engagement</p></div>
   <button className="btn btn-outline-primary" type="button" onClick={load} disabled={loading}>{loading?'Refreshing…':'Refresh data'}</button>
  </div>
  {error&&<div className="alert alert-warning d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
  {success&&<div className="alert alert-success" role="status">{success}</div>}
  <div className="row g-3 mb-3">
   <div className="col-6 col-xl-3"><div className="metric-card h-100"><div className="metric-title">Total leads</div><div className="metric-value">{leads.length}</div><div className="metric-sub">Saved in CRM</div></div></div>
   <div className="col-6 col-xl-3"><div className="metric-card h-100"><div className="metric-title">Overdue follow-ups</div><div className="metric-value text-danger">{overdue.length}</div><div className="metric-sub">Need attention</div></div></div>
   <div className="col-6 col-xl-3"><div className="metric-card h-100"><div className="metric-title">Communication logs</div><div className="metric-value">{logs.length}</div><div className="metric-sub">Recorded messages</div></div></div>
   <div className="col-6 col-xl-3"><div className="metric-card h-100"><div className="metric-title">Templates / rules</div><div className="metric-value">{templates.length} / {automations.length}</div><div className="metric-sub">Configured / draft</div></div></div>
  </div>
  <div className="d-flex flex-wrap gap-2 mb-3" role="tablist" aria-label="CRM sections">
   {[['leads','Leads'],['followups','Follow-ups'],['communications','Communication log'],['templates','Templates'],['automations','Automations']].map(([v,label])=><button key={v} type="button" onClick={()=>setTab(v)} className={'btn btn-sm '+(tab===v?'btn-primary':'btn-outline-primary')}>{label}</button>)}
  </div>

  {tab==='leads'&&<div className="row g-3">
   <div className="col-12 col-xl-4"><form className="panel-card" onSubmit={createLead}>
    <h5 className="mb-3">Add lead</h5>
    <label className="form-label">Name *</label><input className="form-control mb-2" required maxLength="180" value={form.name} onChange={e=>setForm(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Email</label><input type="email" className="form-control mb-2" value={form.email} onChange={e=>setForm(v=>({...v,email:e.target.value}))}/>
    <label className="form-label">Phone</label><input type="tel" className="form-control mb-2" value={form.phone} onChange={e=>setForm(v=>({...v,phone:e.target.value}))}/>
    <label className="form-label">Source</label><select className="form-select mb-2" value={form.source} onChange={e=>setForm(v=>({...v,source:e.target.value}))}>{SOURCES.map(x=><option key={x} value={x}>{x.replace('_',' ')}</option>)}</select>
    <label className="form-label">Initial stage</label><select className="form-select mb-2" value={form.stage} onChange={e=>setForm(v=>({...v,stage:e.target.value}))}>{STAGES.map(x=><option key={x}>{x}</option>)}</select>
    <label className="form-label">Next follow-up (optional)</label><input type="datetime-local" className="form-control mb-2" value={form.next_followup} onChange={e=>setForm(v=>({...v,next_followup:e.target.value}))}/>
    <label className="form-label">Notes</label><textarea className="form-control mb-3" rows="3" value={form.notes} onChange={e=>setForm(v=>({...v,notes:e.target.value}))}/>
    <button className="btn btn-primary w-100" disabled={saving||!form.name.trim()}>{saving?'Saving lead…':'Save lead'}</button>
   </form></div>
   <div className="col-12 col-xl-8"><div className="panel-card">
    <div className="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-3"><div><h5 className="mb-1">Lead register</h5><small className="text-muted">Search, update stages and schedule follow-ups</small></div><span className="status-chip">{filtered.length} leads</span></div>
    <input className="form-control mb-3" placeholder="Search by name, email or phone" value={q} onChange={e=>{setQ(e.target.value);setLeadPage(1)}}/>
    <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Lead</th><th>Source</th><th>Stage</th><th>Next follow-up</th><th>Assigned</th></tr></thead><tbody>
     {shown.map(x=><tr key={x.id}>
      <td><b>{x.name}</b><small className="d-block text-muted">{x.email||x.phone||'—'}</small></td>
      <td>{x.source?.replace('_',' ')||'—'}</td>
      <td><select className="form-select form-select-sm" value={x.stage} onChange={e=>updateStage(x.id,e.target.value)}>{STAGES.map(s=><option key={s}>{s}</option>)}</select></td>
      <td><div className="d-flex gap-1"><input aria-label={'Next follow-up for '+x.name} type="datetime-local" className="form-control form-control-sm" value={followupDraft[x.id]??localDateTime(x.next_followup_at)} onChange={e=>setFollowupDraft(v=>({...v,[x.id]:e.target.value}))}/><button type="button" className="btn btn-sm btn-outline-primary" onClick={()=>saveFollowup(x)}>Save</button></div></td>
      <td>{x.assigned_to_name||'—'}</td>
     </tr>)}
     {!shown.length&&<tr><td colSpan="5" className="text-muted text-center py-4">{loading?'Loading leads…':'No leads found. Add a new lead using the form.'}</td></tr>}
    </tbody></table></div>
    <Pagination page={leadPage} pageSize={pageSize} total={filtered.length} onPageChange={setLeadPage} onPageSizeChange={v=>{setPageSize(v);setLeadPage(1)}} label="leads"/>
   </div></div>
  </div>}

  {tab==='followups'&&<div className="panel-card">
   <div className="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-3"><div><h5 className="mb-1">Overdue follow-ups</h5><small className="text-muted">Contact the customer, then mark the follow-up complete</small></div><span className="status-chip">{overdue.length} overdue</span></div>
   {shownFollowups.map(x=><div className="d-flex flex-wrap justify-content-between align-items-center gap-2 border-bottom py-3" key={x.id}>
    <div><b>{x.name}</b><span className="text-muted ms-2">{x.phone||x.email||''}</span><small className="d-block text-danger">Due: {x.next_followup_at?new Date(x.next_followup_at).toLocaleString():'—'}</small><small className="text-muted">{x.stage} · {x.source}</small></div>
    <button type="button" className="btn btn-sm btn-outline-success" onClick={()=>completeFollowup(x)}>Mark contacted</button>
   </div>)}
   {!overdue.length&&<p className="text-muted mb-0">{loading?'Loading follow-ups…':'No overdue follow-ups.'}</p>}
   <div className="mt-3"><Pagination page={followPage} pageSize={pageSize} total={overdue.length} onPageChange={setFollowPage} onPageSizeChange={setPageSize} label="follow-ups"/></div>
  </div>}

  {tab==='communications'&&<div className="panel-card">
   <h5 className="mb-1">Communication history</h5><p className="text-muted small">Messages recorded by connected communication workflows.</p>
   <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Channel</th><th>Recipient</th><th>Subject</th><th>Status</th><th>Created</th></tr></thead><tbody>
    {shownLogs.map(x=><tr key={x.id}><td>{x.channel}</td><td>{x.recipient}</td><td>{x.subject||'—'}</td><td><span className="status-chip">{x.status}</span>{x.error&&<small className="d-block text-danger">{x.error}</small>}</td><td>{x.created_at?new Date(x.created_at).toLocaleString():'—'}</td></tr>)}
    {!shownLogs.length&&<tr><td colSpan="5" className="text-center text-muted py-4">No communication records yet.</td></tr>}
   </tbody></table></div>
   <Pagination page={logPage} pageSize={pageSize} total={logs.length} onPageChange={setLogPage} onPageSizeChange={setPageSize} label="communications"/>
  </div>}

  {tab==='templates'&&<div className="row g-3">
   <div className="col-12 col-xl-5"><form className="panel-card" onSubmit={createTemplate}>
    <h5 className="mb-3">Create communication template</h5>
    <label className="form-label">Template code *</label><input className="form-control mb-2" required maxLength="80" value={templateForm.code} onChange={e=>setTemplateForm(v=>({...v,code:e.target.value.toUpperCase()}))} placeholder="WELCOME_CUSTOMER"/>
    <label className="form-label">Template name *</label><input className="form-control mb-2" required value={templateForm.name} onChange={e=>setTemplateForm(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Channel</label><select className="form-select mb-2" value={templateForm.channel} onChange={e=>setTemplateForm(v=>({...v,channel:e.target.value}))}><option value="email">Email</option><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option></select>
    <label className="form-label">Subject (email)</label><input className="form-control mb-2" value={templateForm.subject} onChange={e=>setTemplateForm(v=>({...v,subject:e.target.value}))}/>
    <label className="form-label">Category</label><select className="form-select mb-2" value={templateForm.category} onChange={e=>setTemplateForm(v=>({...v,category:e.target.value}))}><option value="transactional">Transactional</option><option value="marketing">Marketing</option><option value="support">Support</option></select>
    <label className="form-label">Message body *</label><textarea className="form-control mb-3" rows="5" required value={templateForm.body} onChange={e=>setTemplateForm(v=>({...v,body:e.target.value}))} placeholder="Hello {{name}}, thank you for your interest…"/>
    <button className="btn btn-primary w-100" disabled={saving}>{saving?'Saving…':'Save template'}</button>
   </form></div>
   <div className="col-12 col-xl-7"><div className="panel-card"><h5 className="mb-3">Saved templates</h5>
    {shownTemplates.map(x=><div className="border-bottom py-3" key={x.id}><div className="d-flex justify-content-between gap-2"><b>{x.name}</b><span className="status-chip">{x.channel}</span></div><small className="text-muted">{x.code} · {x.category}</small><p className="mb-1 mt-2">{x.body}</p></div>)}
    {!shownTemplates.length&&<p className="text-muted">No templates configured. Create one using the form.</p>}
    <Pagination page={templatePage} pageSize={pageSize} total={templates.length} onPageChange={setTemplatePage} onPageSizeChange={setPageSize} label="templates"/>
   </div></div>
  </div>}

  {tab==='automations'&&<div className="row g-3">
   <div className="col-12 col-xl-5"><form className="panel-card" onSubmit={createAutomation}>
    <h5 className="mb-2">Create automation draft</h5><p className="text-muted small">Drafts require approval and remain inactive until an automation dispatcher is enabled.</p>
    <label className="form-label">Rule name *</label><input className="form-control mb-2" required value={automationForm.name} onChange={e=>setAutomationForm(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Trigger event</label><select className="form-select mb-2" value={automationForm.trigger_event} onChange={e=>setAutomationForm(v=>({...v,trigger_event:e.target.value}))}><option value="lead_created">Lead created</option><option value="order_created">Order created</option><option value="order_paid">Order paid</option><option value="tryon_succeeded">Virtual Try-On completed</option><option value="followup_due">Follow-up due</option></select>
    <label className="form-label">Template</label><select className="form-select mb-2" required value={automationForm.template_id} onChange={e=>setAutomationForm(v=>({...v,template_id:e.target.value}))}><option value="">Select a template</option>{templates.map(t=><option key={t.id} value={t.id}>{t.name} · {t.channel}</option>)}</select>
    <div className="row g-2"><div className="col-6"><label className="form-label">Delay (minutes)</label><input type="number" className="form-control mb-2" min="0" max="525600" value={automationForm.delay_minutes} onChange={e=>setAutomationForm(v=>({...v,delay_minutes:e.target.value}))}/></div><div className="col-6"><label className="form-label">Max attempts</label><input type="number" className="form-control mb-2" min="1" max="10" value={automationForm.max_attempts} onChange={e=>setAutomationForm(v=>({...v,max_attempts:e.target.value}))}/></div></div>
    <div className="form-check mb-2"><input id="crm-hours" type="checkbox" className="form-check-input" checked={automationForm.working_hours_only} onChange={e=>setAutomationForm(v=>({...v,working_hours_only:e.target.checked}))}/><label className="form-check-label" htmlFor="crm-hours">Send only during working hours</label></div>
    <label className="form-label">Stop condition (optional)</label><input className="form-control mb-3" value={automationForm.stop_condition} onChange={e=>setAutomationForm(v=>({...v,stop_condition:e.target.value}))}/>
    <button className="btn btn-primary w-100" disabled={saving||!templates.length}>{saving?'Saving…':'Save automation draft'}</button>
   </form></div>
   <div className="col-12 col-xl-7"><div className="panel-card"><h5 className="mb-3">Automation rules</h5>
    {shownAutomations.map(x=><div className="border-bottom py-3" key={x.id}><div className="d-flex flex-wrap justify-content-between gap-2"><b>{x.name}</b><span className="status-chip">{x.is_active?'Active':'Draft · approval required'}</span></div><small className="text-muted">{x.trigger_event} · {x.channel} · {x.delay_minutes} minute delay</small><div className="small mt-1">{x.working_hours_only?'Working-hours only':'Any time'} · Max attempts: {x.max_attempts}</div></div>)}
    {!shownAutomations.length&&<p className="text-muted">No automation drafts yet.</p>}
    <Pagination page={automationPage} pageSize={pageSize} total={automations.length} onPageChange={setAutomationPage} onPageSizeChange={setPageSize} label="automation rules"/>
   </div></div>
  </div>}
 </section>;
}
