import {useCallback,useEffect,useState} from 'react';
import {api} from './store/auth';
import Pagination from './Pagination';

const STAGES=['New','Contacted','Interested','Follow-up','Converted','Lost','Not Interested','On Hold'];
const SOURCES=['website','kiosk','whatsapp','phone','vto','social_media','physical_showroom'];
const EMPTY_LEAD={name:'',email:'',phone:'',source:'website',stage:'New',notes:'',next_followup_at:''};
const EMPTY_TEMPLATE={code:'',name:'',channel:'email',subject:'',body:'',category:'transactional'};
const EMPTY_AUTOMATION={name:'',trigger_event:'lead_created',template_id:'',delay_minutes:0,max_attempts:1,working_hours_only:true,stop_condition:''};

function messageOf(error,fallback){
 const detail=error?.response?.data?.detail;
 if(typeof detail==='string')return detail;
 if(detail&&typeof detail==='object')return detail.message||JSON.stringify(detail);
 return fallback;
}

export default function CRMWorkspace(){
 const [tab,setTab]=useState('leads');
 const [leads,setLeads]=useState([]),[overdue,setOverdue]=useState([]),[logs,setLogs]=useState([]),[templates,setTemplates]=useState([]),[automations,setAutomations]=useState([]);
 const [form,setForm]=useState(EMPTY_LEAD),[templateForm,setTemplateForm]=useState(EMPTY_TEMPLATE),[automationForm,setAutomationForm]=useState(EMPTY_AUTOMATION);
 const [query,setQuery]=useState(''),[leadPage,setLeadPage]=useState(1),[logPage,setLogPage]=useState(1),[followPage,setFollowPage]=useState(1),[templatePage,setTemplatePage]=useState(1),[pageSize,setPageSize]=useState(20);
 const [loading,setLoading]=useState(false),[saving,setSaving]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');

 const load=useCallback(async()=>{
  setLoading(true);setError('');
  const requests=[
   ['leads',()=>api.get('/crm/leads',{params:{limit:500,offset:0}})],
   ['followups',()=>api.get('/crm/follow-ups/overdue')],
   ['communications',()=>api.get('/crm/communications',{params:{limit:500,offset:0}})],
   ['templates',()=>api.get('/crm/templates')],
   ['automations',()=>api.get('/crm/automations')]
  ];
  const results=await Promise.allSettled(requests.map(([,run])=>run()));
  const failures=[];
  results.forEach((result,index)=>{
   const key=requests[index][0];
   if(result.status==='rejected'){failures.push(key+': '+messageOf(result.reason,'request failed'));return;}
   const data=result.value.data;
   if(key==='leads')setLeads(data.items||[]);
   if(key==='followups')setOverdue(data.items||[]);
   if(key==='communications')setLogs(data.items||[]);
   if(key==='templates')setTemplates(data.items||[]);
   if(key==='automations')setAutomations(data.items||[]);
  });
  if(failures.length)setError('Some CRM data could not be loaded. '+failures.join(' · '));
  setLoading(false);
 },[]);

 useEffect(()=>{load()},[load]);

 async function createLead(event){
  event.preventDefault();setSaving(true);setError('');setNotice('');
  try{
   const payload={...form,name:form.name.trim(),email:form.email.trim()||null,phone:form.phone.trim()||null,notes:form.notes.trim()||null,
    next_followup_at:form.next_followup_at?new Date(form.next_followup_at).toISOString():null};
   const response=await api.post('/crm/leads',payload);
   setForm(EMPTY_LEAD);
   setNotice('Lead saved successfully. Reference: '+response.data.id);
   await load();
  }catch(e){setError(messageOf(e,'Lead could not be saved. Please check the details and try again.'));}
  finally{setSaving(false);}
 }

 async function updateStage(id,stage){
  setError('');setNotice('');
  try{await api.patch('/crm/leads/'+id,{stage});setNotice('Lead stage updated.');await load();}
  catch(e){setError(messageOf(e,'Unable to update lead stage.'));}
 }

 async function createTemplate(event){
  event.preventDefault();setSaving(true);setError('');setNotice('');
  try{
   const payload={...templateForm,code:templateForm.code.trim(),name:templateForm.name.trim(),body:templateForm.body.trim(),subject:templateForm.subject.trim()||null};
   const response=await api.post('/crm/templates',payload);
   setTemplateForm(EMPTY_TEMPLATE);setNotice('Message template created. Reference: '+response.data.id);await load();
  }catch(e){setError(messageOf(e,'Template could not be saved.'));}
  finally{setSaving(false);}
 }

 async function createAutomation(event){
  event.preventDefault();setSaving(true);setError('');setNotice('');
  try{
   const payload={...automationForm,delay_minutes:Number(automationForm.delay_minutes),max_attempts:Number(automationForm.max_attempts)};
   const response=await api.post('/crm/automations',payload);
   setAutomationForm(EMPTY_AUTOMATION);setNotice('Automation saved as a draft and requires approval before activation. Reference: '+response.data.id);await load();
  }catch(e){setError(messageOf(e,'Automation could not be saved.'));}
  finally{setSaving(false);}
 }

 const filtered=leads.filter(x=>[x.name,x.email,x.phone,x.sku].join(' ').toLowerCase().includes(query.toLowerCase()));
 const pageRows=filtered.slice((leadPage-1)*pageSize,leadPage*pageSize);
 const logRows=logs.slice((logPage-1)*pageSize,logPage*pageSize);
 const followRows=overdue.slice((followPage-1)*pageSize,followPage*pageSize);
 const templateRows=templates.slice((templatePage-1)*pageSize,templatePage*pageSize);
 const tabs=[['leads','Leads'],['followups','Follow-ups'],['communications','Communications'],['templates','Templates'],['automations','Automations']];

 return <section className="container-fluid py-3">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><h3 className="fw-bold mb-1">Customer CRM</h3><p className="text-muted mb-0">Lead management, follow-ups, customer communications and workflow drafts</p></div>
   <button className="btn btn-outline-primary" type="button" onClick={load} disabled={loading}>{loading?'Refreshing…':'Refresh CRM'}</button>
  </div>
  {error&&<div className="alert alert-danger" role="alert">{error}</div>}
  {notice&&<div className="alert alert-success" role="status">{notice}</div>}
  <div className="row g-3 mb-3">
   {[['Total leads',leads.length],['Overdue follow-ups',overdue.length],['Communication logs',logs.length],['Message templates',templates.length]].map(([label,value])=><div className="col-6 col-xl-3" key={label}><div className="metric-card h-100"><div className="metric-title">{label}</div><div className="metric-value">{value}</div></div></div>)}
  </div>
  <div className="d-flex flex-wrap gap-2 mb-3">{tabs.map(([key,label])=><button type="button" key={key} onClick={()=>setTab(key)} className={`btn btn-sm ${tab===key?'btn-primary':'btn-outline-primary'}`}>{label}</button>)}</div>

  {tab==='leads'&&<div className="row g-3">
   <div className="col-12 col-xl-4"><form className="panel-card h-100" onSubmit={createLead}>
    <h5 className="mb-1">Add lead</h5><p className="text-muted small">Save a new lead and add it to the shared customer pipeline.</p>
    <label className="form-label">Name *</label><input className="form-control mb-2" required maxLength="180" value={form.name} onChange={e=>setForm(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Email</label><input type="email" className="form-control mb-2" value={form.email} onChange={e=>setForm(v=>({...v,email:e.target.value}))}/>
    <label className="form-label">Phone</label><input type="tel" className="form-control mb-2" value={form.phone} onChange={e=>setForm(v=>({...v,phone:e.target.value}))}/>
    <label className="form-label">Lead source</label><select className="form-select mb-2" value={form.source} onChange={e=>setForm(v=>({...v,source:e.target.value}))}>{SOURCES.map(x=><option key={x} value={x}>{x.replaceAll('_',' ')}</option>)}</select>
    <label className="form-label">Stage</label><select className="form-select mb-2" value={form.stage} onChange={e=>setForm(v=>({...v,stage:e.target.value}))}>{STAGES.map(x=><option key={x}>{x}</option>)}</select>
    <label className="form-label">Next follow-up</label><input type="datetime-local" className="form-control mb-2" value={form.next_followup_at} onChange={e=>setForm(v=>({...v,next_followup_at:e.target.value}))}/>
    <label className="form-label">Notes</label><textarea className="form-control mb-3" rows="3" value={form.notes} onChange={e=>setForm(v=>({...v,notes:e.target.value}))}/>
    <button className="btn btn-primary w-100" disabled={saving}>{saving?'Saving lead…':'Save lead'}</button>
   </form></div>
   <div className="col-12 col-xl-8"><div className="panel-card h-100">
    <div className="d-flex flex-wrap justify-content-between gap-2 mb-3"><div><h5 className="mb-1">Lead pipeline</h5><small className="text-muted">{filtered.length} matching lead(s)</small></div><input className="form-control" style={{maxWidth:280}} placeholder="Search name, email or phone" value={query} onChange={e=>{setQuery(e.target.value);setLeadPage(1)}}/></div>
    <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Lead</th><th>Source</th><th>Stage</th><th>Follow-up</th></tr></thead><tbody>
     {pageRows.map(x=><tr key={x.id}><td><b>{x.name}</b><small className="d-block text-muted">{x.email||x.phone||'No contact details'}</small></td><td>{String(x.source||'').replaceAll('_',' ')}</td><td><select className="form-select form-select-sm" value={x.stage} onChange={e=>updateStage(x.id,e.target.value)}>{STAGES.map(s=><option key={s}>{s}</option>)}</select></td><td>{x.next_followup_at?new Date(x.next_followup_at).toLocaleString('en-IN'):'—'}</td></tr>)}
     {!pageRows.length&&<tr><td colSpan="4" className="text-center text-muted py-4">{loading?'Loading leads…':'No leads found. Add your first lead using the form.'}</td></tr>}
    </tbody></table></div>
    <Pagination page={leadPage} pageSize={pageSize} total={filtered.length} onPageChange={setLeadPage} onPageSizeChange={v=>{setPageSize(v);setLeadPage(1)}} label="leads"/>
   </div></div>
  </div>}

  {tab==='followups'&&<div className="panel-card"><h5>Overdue follow-ups</h5><div className="table-responsive"><table className="table align-middle"><thead><tr><th>Lead</th><th>Contact</th><th>Stage</th><th>Due</th></tr></thead><tbody>{followRows.map(x=><tr key={x.id}><td>{x.name}</td><td>{x.phone||x.email||'—'}</td><td>{x.stage}</td><td>{x.next_followup_at?new Date(x.next_followup_at).toLocaleString('en-IN'):'—'}</td></tr>)}{!followRows.length&&<tr><td colSpan="4" className="text-center text-muted py-4">No overdue follow-ups.</td></tr>}</tbody></table></div><Pagination page={followPage} pageSize={pageSize} total={overdue.length} onPageChange={setFollowPage} onPageSizeChange={setPageSize} label="follow-ups"/></div>}

  {tab==='communications'&&<div className="panel-card"><h5>Communication history</h5><div className="table-responsive"><table className="table align-middle"><thead><tr><th>Channel</th><th>Recipient</th><th>Subject</th><th>Status</th><th>Created</th></tr></thead><tbody>{logRows.map(x=><tr key={x.id}><td>{x.channel}</td><td>{x.recipient}</td><td>{x.subject||'—'}</td><td>{x.status}</td><td>{x.created_at?new Date(x.created_at).toLocaleString('en-IN'):'—'}</td></tr>)}{!logRows.length&&<tr><td colSpan="5" className="text-center text-muted py-4">No communication records found.</td></tr>}</tbody></table></div><Pagination page={logPage} pageSize={pageSize} total={logs.length} onPageChange={setLogPage} onPageSizeChange={setPageSize} label="communications"/></div>}

  {tab==='templates'&&<div className="row g-3">
   <div className="col-12 col-xl-4"><form className="panel-card" onSubmit={createTemplate}><h5>Create message template</h5>
    <label className="form-label">Template code *</label><input className="form-control mb-2" required value={templateForm.code} onChange={e=>setTemplateForm(v=>({...v,code:e.target.value}))}/>
    <label className="form-label">Template name *</label><input className="form-control mb-2" required value={templateForm.name} onChange={e=>setTemplateForm(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Channel</label><select className="form-select mb-2" value={templateForm.channel} onChange={e=>setTemplateForm(v=>({...v,channel:e.target.value}))}>{['email','sms','whatsapp'].map(x=><option key={x}>{x}</option>)}</select>
    <label className="form-label">Subject</label><input className="form-control mb-2" value={templateForm.subject} onChange={e=>setTemplateForm(v=>({...v,subject:e.target.value}))}/>
    <label className="form-label">Category</label><select className="form-select mb-2" value={templateForm.category} onChange={e=>setTemplateForm(v=>({...v,category:e.target.value}))}>{['transactional','marketing','service'].map(x=><option key={x}>{x}</option>)}</select>
    <label className="form-label">Message body *</label><textarea className="form-control mb-3" rows="5" required value={templateForm.body} onChange={e=>setTemplateForm(v=>({...v,body:e.target.value}))}/>
    <button className="btn btn-primary w-100" disabled={saving}>{saving?'Saving template…':'Save template'}</button>
   </form></div>
   <div className="col-12 col-xl-8"><div className="panel-card"><h5>Saved templates</h5>{templateRows.map(x=><div className="border-bottom py-3" key={x.id}><div className="d-flex flex-wrap gap-2 align-items-center"><b>{x.name}</b><span className="badge text-bg-light">{x.channel}</span><span className="small text-muted">{x.code} · {x.category}</span></div>{x.subject&&<div className="small mt-1">{x.subject}</div>}<p className="mb-0 mt-1 text-muted">{x.body}</p></div>)}{!templateRows.length&&<p className="text-muted mb-0">No templates have been created yet.</p>}<Pagination page={templatePage} pageSize={pageSize} total={templates.length} onPageChange={setTemplatePage} onPageSizeChange={setPageSize} label="templates"/></div></div>
  </div>}

  {tab==='automations'&&<div className="row g-3">
   <div className="col-12 col-xl-4"><form className="panel-card" onSubmit={createAutomation}><h5>Create automation draft</h5><p className="text-muted small">New rules are saved inactive and must be approved before activation.</p>
    <label className="form-label">Automation name *</label><input className="form-control mb-2" required value={automationForm.name} onChange={e=>setAutomationForm(v=>({...v,name:e.target.value}))}/>
    <label className="form-label">Trigger event</label><select className="form-select mb-2" value={automationForm.trigger_event} onChange={e=>setAutomationForm(v=>({...v,trigger_event:e.target.value}))}>{['lead_created','lead_stage_changed','followup_due','order_placed','tryon_completed','cart_abandoned'].map(x=><option key={x}>{x}</option>)}</select>
    <label className="form-label">Message template *</label><select className="form-select mb-2" required value={automationForm.template_id} onChange={e=>setAutomationForm(v=>({...v,template_id:e.target.value}))}><option value="">Select template</option>{templates.map(t=><option key={t.id} value={t.id}>{t.name} · {t.channel}</option>)}</select>
    <label className="form-label">Delay (minutes)</label><input type="number" min="0" className="form-control mb-2" value={automationForm.delay_minutes} onChange={e=>setAutomationForm(v=>({...v,delay_minutes:e.target.value}))}/>
    <label className="form-label">Maximum attempts</label><input type="number" min="1" max="10" className="form-control mb-2" value={automationForm.max_attempts} onChange={e=>setAutomationForm(v=>({...v,max_attempts:e.target.value}))}/>
    <label className="form-label">Stop condition (optional)</label><input className="form-control mb-3" value={automationForm.stop_condition} onChange={e=>setAutomationForm(v=>({...v,stop_condition:e.target.value}))}/>
    <div className="form-check mb-3"><input id="crm-working-hours" className="form-check-input" type="checkbox" checked={automationForm.working_hours_only} onChange={e=>setAutomationForm(v=>({...v,working_hours_only:e.target.checked}))}/><label className="form-check-label" htmlFor="crm-working-hours">Run only during working hours</label></div>
    <button className="btn btn-primary w-100" disabled={saving||!templates.length}>{saving?'Saving draft…':'Save automation draft'}</button>
    {!templates.length&&<small className="text-muted d-block mt-2">Create a message template before creating an automation.</small>}
   </form></div>
   <div className="col-12 col-xl-8"><div className="panel-card"><h5>Automation rules</h5><div className="table-responsive"><table className="table align-middle"><thead><tr><th>Rule</th><th>Trigger</th><th>Channel</th><th>Status</th></tr></thead><tbody>{automations.map(x=><tr key={x.id}><td><b>{x.name}</b><small className="d-block text-muted">{x.delay_minutes} min delay · {x.max_attempts} attempt(s)</small></td><td>{x.trigger_event}</td><td>{x.channel}</td><td>{x.is_active?'Active':x.requires_approval?'Draft · Approval required':'Inactive'}</td></tr>)}{!automations.length&&<tr><td colSpan="4" className="text-center text-muted py-4">No automation rules saved yet.</td></tr>}</tbody></table></div></div></div>
  </div>}
 </section>;
}
