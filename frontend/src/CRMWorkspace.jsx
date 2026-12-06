import {useEffect,useState} from 'react';
import {api} from './store/auth';
import Pagination from './Pagination';

const LEAD_STAGES=['New','Contacted','Interested','Follow-up','Converted','Lost','Not Interested','On Hold'];
const LEAD_SOURCES=['website','kiosk','whatsapp','phone','vto','social_media','physical_showroom'];

export default function CRMWorkspace(){
 const [tab,setTab]=useState('leads');
 const [leads,setLeads]=useState([]);
 const [overdue,setOverdue]=useState([]);
 const [logs,setLogs]=useState([]);
 const [templates,setTemplates]=useState([]);
 const [automations,setAutomations]=useState([]);
 const [query,setQuery]=useState('');
 const [leadPage,setLeadPage]=useState(1);
 const [logPage,setLogPage]=useState(1);
 const [followPage,setFollowPage]=useState(1);
 const [templatePage,setTemplatePage]=useState(1);
 const [automationPage,setAutomationPage]=useState(1);
 const [pageSize,setPageSize]=useState(20);
 const [loading,setLoading]=useState(false);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [message,setMessage]=useState('');
 const [leadForm,setLeadForm]=useState({name:'',email:'',phone:'',source:'website',stage:'New',notes:'',next_followup_at:''});
 const [templateForm,setTemplateForm]=useState({code:'',name:'',channel:'email',subject:'',body:'',category:'transactional'});
 const [automationForm,setAutomationForm]=useState({name:'',trigger_event:'lead_created',template_id:'',delay_minutes:0,max_attempts:1,working_hours_only:true,stop_condition:''});

 async function load(){
  setLoading(true);setError('');
  const results=await Promise.allSettled([
   api.get('/crm/leads',{params:{limit:100,offset:0}}),
   api.get('/crm/follow-ups/overdue'),
   api.get('/crm/communications',{params:{limit:100,offset:0}}),
   api.get('/crm/templates'),
   api.get('/crm/automations')
  ]);
  const labels=['leads','follow-ups','communications','templates','automation drafts'];
  const setters=[setLeads,setOverdue,setLogs,setTemplates,setAutomations];
  results.forEach((result,index)=>{
   if(result.status==='fulfilled'){
    const data=result.value.data;
    setters[index](Array.isArray(data)?data:(data.items||[]));
   }else if(index===0||index===3){
    setError(result.reason?.response?.data?.detail||`Unable to load CRM ${labels[index]}`);
   }
  });
  setLoading(false);
 }

 useEffect(()=>{load()},[]);

 async function createLead(e){
  e.preventDefault();setBusy(true);setError('');setMessage('');
  try{
   const payload={...leadForm,next_followup_at:leadForm.next_followup_at?new Date(leadForm.next_followup_at).toISOString():null};
   await api.post('/crm/leads',payload);
   setLeadForm({name:'',email:'',phone:'',source:'website',stage:'New',notes:'',next_followup_at:''});
   await load();setTab('leads');setMessage('Lead saved successfully.');
  }catch(e){setError(e.response?.data?.detail||'Lead creation failed. The lead was not saved.')}
  finally{setBusy(false)}
 }

 async function updateStage(id,value){
  setBusy(true);setError('');setMessage('');
  try{await api.patch(`/crm/leads/${id}`,{stage:value});await load();setMessage('Lead stage updated.')}
  catch(e){setError(e.response?.data?.detail||'Unable to update lead stage')}
  finally{setBusy(false)}
 }

 async function createTemplate(e){
  e.preventDefault();setBusy(true);setError('');setMessage('');
  try{
   await api.post('/crm/templates',templateForm);
   setTemplateForm({code:'',name:'',channel:'email',subject:'',body:'',category:'transactional'});
   await load();setTab('templates');setMessage('Message template created.');
  }catch(e){setError(e.response?.data?.detail||'Template could not be saved')}
  finally{setBusy(false)}
 }

 async function createAutomation(e){
  e.preventDefault();setBusy(true);setError('');setMessage('');
  try{
   const payload={...automationForm,delay_minutes:Number(automationForm.delay_minutes),max_attempts:Number(automationForm.max_attempts)};
   const {data}=await api.post('/crm/automations',payload);
   setAutomationForm({name:'',trigger_event:'lead_created',template_id:'',delay_minutes:0,max_attempts:1,working_hours_only:true,stop_condition:''});
   await load();setTab('automations');
   setMessage(data.status==='draft_requires_approval'?'Automation saved as a draft. It is inactive until approved.':'Automation draft saved.');
  }catch(e){setError(e.response?.data?.detail||'Automation draft could not be saved')}
  finally{setBusy(false)}
 }

 const filtered=leads.filter(x=>[x.name,x.email,x.phone,x.source,x.stage].join(' ').toLowerCase().includes(query.toLowerCase()));
 const shownLeads=filtered.slice((leadPage-1)*pageSize,leadPage*pageSize);
 const shownLogs=logs.slice((logPage-1)*pageSize,logPage*pageSize);
 const shownFollowups=overdue.slice((followPage-1)*pageSize,followPage*pageSize);
 const shownTemplates=templates.slice((templatePage-1)*pageSize,templatePage*pageSize);
 const shownAutomations=automations.slice((automationPage-1)*pageSize,automationPage*pageSize);

 return <section className="container-fluid py-3">
  <div className="d-flex flex-wrap justify-content-between align-items-center mb-3 gap-2">
   <div><h3 className="fw-bold mb-1">Customer CRM</h3><p className="text-muted mb-0">Leads, customer follow-ups, communication templates and automation drafts</p></div>
   <button className="btn btn-outline-primary" onClick={load} disabled={loading}>{loading?'Refreshing…':'Refresh'}</button>
  </div>
  {error&&<div className="alert alert-danger" role="alert">{String(error)}</div>}
  {message&&<div className="alert alert-success" role="status">{message}</div>}
  <div className="row g-3 mb-3">
   <div className="col-6 col-md-4 col-xl"><div className="metric-card"><div className="metric-title">Total leads</div><div className="metric-value">{leads.length}</div></div></div>
   <div className="col-6 col-md-4 col-xl"><div className="metric-card"><div className="metric-title">Overdue follow-ups</div><div className="metric-value">{overdue.length}</div></div></div>
   <div className="col-6 col-md-4 col-xl"><div className="metric-card"><div className="metric-title">Communication logs</div><div className="metric-value">{logs.length}</div></div></div>
   <div className="col-6 col-md-4 col-xl"><div className="metric-card"><div className="metric-title">Templates</div><div className="metric-value">{templates.length}</div></div></div>
   <div className="col-6 col-md-4 col-xl"><div className="metric-card"><div className="metric-title">Automation drafts</div><div className="metric-value">{automations.length}</div></div></div>
  </div>
  <div className="d-flex flex-wrap gap-2 mb-3" role="tablist" aria-label="CRM sections">
   {[
    ['leads','Leads'],['followups','Follow-ups'],['communications','Communication log'],['templates','Templates'],['automations','Automations']
   ].map(([value,label])=><button key={value} type="button" role="tab" aria-selected={tab===value} onClick={()=>setTab(value)} className={`btn btn-sm ${tab===value?'btn-primary':'btn-outline-primary'}`}>{label}</button>)}
  </div>

  {tab==='leads'&&<div className="row g-3">
   <div className="col-12 col-xl-4">
    <form className="panel-card p-3" onSubmit={createLead}>
     <h5>Add lead</h5>
     <label className="form-label">Name</label><input className="form-control mb-2" required maxLength="180" value={leadForm.name} onChange={e=>setLeadForm(v=>({...v,name:e.target.value}))}/>
     <label className="form-label">Email</label><input type="email" className="form-control mb-2" value={leadForm.email} onChange={e=>setLeadForm(v=>({...v,email:e.target.value}))}/>
     <label className="form-label">Phone</label><input className="form-control mb-2" value={leadForm.phone} onChange={e=>setLeadForm(v=>({...v,phone:e.target.value}))}/>
     <label className="form-label">Source</label><select className="form-select mb-2" value={leadForm.source} onChange={e=>setLeadForm(v=>({...v,source:e.target.value}))}>{LEAD_SOURCES.map(x=><option key={x} value={x}>{x.replaceAll('_',' ')}</option>)}</select>
     <label className="form-label">Stage</label><select className="form-select mb-2" value={leadForm.stage} onChange={e=>setLeadForm(v=>({...v,stage:e.target.value}))}>{LEAD_STAGES.map(x=><option key={x}>{x}</option>)}</select>
     <label className="form-label">Next follow-up (optional)</label><input type="datetime-local" className="form-control mb-2" value={leadForm.next_followup_at} onChange={e=>setLeadForm(v=>({...v,next_followup_at:e.target.value}))}/>
     <label className="form-label">Notes</label><textarea className="form-control mb-3" rows="3" value={leadForm.notes} onChange={e=>setLeadForm(v=>({...v,notes:e.target.value}))}/>
     <button className="btn btn-primary w-100" disabled={busy}>{busy?'Saving lead…':'Save lead'}</button>
    </form>
   </div>
   <div className="col-12 col-xl-8">
    <div className="panel-card p-3">
     <div className="d-flex flex-wrap justify-content-between gap-2 mb-3"><h5 className="mb-0">Lead register</h5><span className="small text-muted">{filtered.length} results</span></div>
     <input className="form-control mb-3" placeholder="Search name, email, phone, source or stage" value={query} onChange={e=>{setQuery(e.target.value);setLeadPage(1)}}/>
     <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Lead</th><th>Source</th><th>Stage</th><th>Next follow-up</th></tr></thead><tbody>
      {shownLeads.map(x=><tr key={x.id}><td><b>{x.name}</b><small className="d-block text-muted">{x.email||x.phone||'—'}</small></td><td>{x.source?.replaceAll('_',' ')||'—'}</td><td><select className="form-select form-select-sm" value={x.stage} disabled={busy} onChange={e=>updateStage(x.id,e.target.value)}>{LEAD_STAGES.map(s=><option key={s}>{s}</option>)}</select></td><td>{x.next_followup_at?new Date(x.next_followup_at).toLocaleString('en-IN'):'—'}</td></tr>)}
      {!shownLeads.length&&<tr><td colSpan="4" className="text-muted text-center py-4">{loading?'Loading leads…':'No leads found.'}</td></tr>}
     </tbody></table></div>
     <Pagination page={leadPage} pageSize={pageSize} total={filtered.length} onPageChange={setLeadPage} onPageSizeChange={v=>{setPageSize(v);setLeadPage(1)}} label="leads"/>
    </div>
   </div>
  </div>}

  {tab==='followups'&&<div className="panel-card p-3"><h5>Overdue follow-ups</h5>
   <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Lead</th><th>Contact</th><th>Due</th><th>Stage</th></tr></thead><tbody>
    {shownFollowups.map(x=><tr key={x.id}><td><b>{x.name}</b></td><td>{x.phone||x.email||'—'}</td><td>{x.next_followup_at?new Date(x.next_followup_at).toLocaleString('en-IN'):'—'}</td><td>{x.stage}</td></tr>)}
    {!shownFollowups.length&&<tr><td colSpan="4" className="text-center text-muted py-4">No overdue follow-ups.</td></tr>}
   </tbody></table></div>
   <Pagination page={followPage} pageSize={pageSize} total={overdue.length} onPageChange={setFollowPage} onPageSizeChange={v=>{setPageSize(v);setFollowPage(1)}} label="follow-ups"/>
  </div>}

  {tab==='communications'&&<div className="panel-card p-3"><h5>Unified communication history</h5>
   <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Channel</th><th>Recipient</th><th>Subject</th><th>Status</th><th>Created</th></tr></thead><tbody>
    {shownLogs.map(x=><tr key={x.id}><td>{x.channel}</td><td>{x.recipient}</td><td>{x.subject||'—'}</td><td>{x.status}</td><td>{x.created_at?new Date(x.created_at).toLocaleString('en-IN'):'—'}</td></tr>)}
    {!shownLogs.length&&<tr><td colSpan="5" className="text-center text-muted py-4">No communication records yet.</td></tr>}
   </tbody></table></div>
   <Pagination page={logPage} pageSize={pageSize} total={logs.length} onPageChange={setLogPage} onPageSizeChange={v=>{setPageSize(v);setLogPage(1)}} label="communications"/>
  </div>}

  {tab==='templates'&&<div className="row g-3">
   <div className="col-12 col-lg-5"><form className="panel-card p-3" onSubmit={createTemplate}>
    <h5>Create message template</h5>
    <label className="form-label">Template code</label><input className="form-control mb-2" required maxLength="80" value={templateForm.code} onChange={e=>setTemplateForm(v=>({...v,code:e.target.value}))} placeholder="e.g. LEAD_FOLLOWUP"/>
    <label className="form-label">Template name</label><input className="form-control mb-2" required maxLength="160" value={templateForm.name} onChange={e=>setTemplateForm(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Channel</label><select className="form-select mb-2" value={templateForm.channel} onChange={e=>setTemplateForm(v=>({...v,channel:e.target.value}))}><option value="email">Email</option><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option></select>
    <label className="form-label">Category</label><select className="form-select mb-2" value={templateForm.category} onChange={e=>setTemplateForm(v=>({...v,category:e.target.value}))}><option value="transactional">Transactional</option><option value="marketing">Marketing</option><option value="follow_up">Follow-up</option></select>
    {templateForm.channel==='email'&&<><label className="form-label">Email subject</label><input className="form-control mb-2" value={templateForm.subject} onChange={e=>setTemplateForm(v=>({...v,subject:e.target.value}))}/></>}
    <label className="form-label">Message body</label><textarea className="form-control mb-3" rows="5" required value={templateForm.body} onChange={e=>setTemplateForm(v=>({...v,body:e.target.value}))}/>
    <button className="btn btn-primary w-100" disabled={busy}>{busy?'Saving template…':'Save template'}</button>
   </form></div>
   <div className="col-12 col-lg-7"><div className="panel-card p-3"><h5>Saved templates</h5>
    {shownTemplates.map(x=><div className="border-bottom py-3" key={x.id}><div className="d-flex flex-wrap justify-content-between gap-2"><b>{x.name}</b><span className="badge text-bg-light">{x.channel}</span></div><small className="text-muted">{x.code} · {x.category}</small><p className="mb-0 mt-2">{x.body}</p></div>)}
    {!shownTemplates.length&&<p className="text-muted mb-0">No templates created yet.</p>}
    <Pagination page={templatePage} pageSize={pageSize} total={templates.length} onPageChange={setTemplatePage} onPageSizeChange={v=>{setPageSize(v);setTemplatePage(1)}} label="templates"/>
   </div></div>
  </div>}

  {tab==='automations'&&<div className="row g-3">
   <div className="col-12 col-lg-5"><form className="panel-card p-3" onSubmit={createAutomation}>
    <h5>Create automation draft</h5>
    <label className="form-label">Automation name</label><input className="form-control mb-2" required value={automationForm.name} onChange={e=>setAutomationForm(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Trigger</label><select className="form-select mb-2" value={automationForm.trigger_event} onChange={e=>setAutomationForm(v=>({...v,trigger_event:e.target.value}))}><option value="lead_created">Lead created</option><option value="follow_up_due">Follow-up due</option><option value="order_placed">Order placed</option><option value="tryon_completed">Virtual Try-On completed</option></select>
    <label className="form-label">Message template</label><select className="form-select mb-2" required value={automationForm.template_id} onChange={e=>setAutomationForm(v=>({...v,template_id:e.target.value}))}><option value="">Select template</option>{templates.map(x=><option key={x.id} value={x.id}>{x.name} · {x.channel}</option>)}</select>
    <div className="row g-2"><div className="col-6"><label className="form-label">Delay (minutes)</label><input type="number" min="0" max="43200" className="form-control mb-2" value={automationForm.delay_minutes} onChange={e=>setAutomationForm(v=>({...v,delay_minutes:e.target.value}))}/></div><div className="col-6"><label className="form-label">Max attempts</label><input type="number" min="1" max="5" className="form-control mb-2" value={automationForm.max_attempts} onChange={e=>setAutomationForm(v=>({...v,max_attempts:e.target.value}))}/></div></div>
    <label className="form-label">Stop condition (optional)</label><input className="form-control mb-2" value={automationForm.stop_condition} onChange={e=>setAutomationForm(v=>({...v,stop_condition:e.target.value}))}/>
    <div className="form-check mb-3"><input id="crm-hours" className="form-check-input" type="checkbox" checked={automationForm.working_hours_only} onChange={e=>setAutomationForm(v=>({...v,working_hours_only:e.target.checked}))}/><label className="form-check-label" htmlFor="crm-hours">Send during working hours only</label></div>
    <button className="btn btn-primary w-100" disabled={busy||!templates.length}>{busy?'Saving draft…':'Save automation draft'}</button>
    <small className="text-muted d-block mt-2">New automations are saved inactive and require approval before they can run.</small>
   </form></div>
   <div className="col-12 col-lg-7"><div className="panel-card p-3"><h5>Automation drafts</h5>
    {shownAutomations.map(x=><div className="border-bottom py-3" key={x.id}><div className="d-flex flex-wrap justify-content-between gap-2"><b>{x.name}</b><span className="badge text-bg-warning">Draft · approval required</span></div><div className="small text-muted">{x.trigger_event} · {x.channel} · {x.delay_minutes} minute delay · {x.max_attempts} attempt(s)</div><div className="small mt-1">{x.working_hours_only?'Working hours only':'Any time'}</div></div>)}
    {!shownAutomations.length&&<p className="text-muted mb-0">No automation drafts created yet.</p>}
    <Pagination page={automationPage} pageSize={pageSize} total={automations.length} onPageChange={setAutomationPage} onPageSizeChange={v=>{setPageSize(v);setAutomationPage(1)}} label="automation drafts"/>
   </div></div>
  </div>}
 </section>;
}
