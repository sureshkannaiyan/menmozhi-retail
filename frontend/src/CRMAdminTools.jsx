import {useCallback,useEffect,useState} from "react";
import {api} from "./store/auth";

const templateDefault={code:"",name:"",channel:"email",subject:"",body:"",category:"marketing"};
const automationDefault={name:"",trigger_event:"lead_created",template_id:"",delay_minutes:0,max_attempts:1,working_hours_only:true,stop_condition:"customer_opt_out"};

function messageOf(error,fallback){
 const detail=error?.response?.data?.detail;
 if(typeof detail==="string") return detail;
 if(detail?.message) return detail.message;
 if(Array.isArray(detail)) return detail.map(x=>x.msg||"Validation error").join("; ");
 return error?.message||fallback;
}

export default function CRMAdminTools(){
 const [tab,setTab]=useState("templates");
 const [templates,setTemplates]=useState([]);
 const [automations,setAutomations]=useState([]);
 const [template,setTemplate]=useState(templateDefault);
 const [automation,setAutomation]=useState(automationDefault);
 const [busy,setBusy]=useState(false);
 const [loading,setLoading]=useState(false);
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");

 const load=useCallback(async()=>{
  setLoading(true);setError("");
  const results=await Promise.allSettled([api.get("/crm/templates"),api.get("/crm/automations")]);
  if(results[0].status==="fulfilled") setTemplates(results[0].value.data.items||[]);
  else setError("Templates: "+messageOf(results[0].reason,"Unable to load templates"));
  if(results[1].status==="fulfilled") setAutomations(results[1].value.data.items||[]);
  else setError(old=>(old?old+" · ":"")+"Automations: "+messageOf(results[1].reason,"Unable to load automation drafts"));
  setLoading(false);
 },[]);
 useEffect(()=>{load()},[load]);

 async function saveTemplate(event){
  event.preventDefault();setBusy(true);setError("");setNotice("");
  try{
   const payload={...template,code:template.code.trim().toUpperCase(),name:template.name.trim(),body:template.body.trim()};
   const result=await api.post("/crm/templates",payload);
   setTemplate(templateDefault);
   setNotice("Message template saved.");
   await load();
  }catch(error){setError(messageOf(error,"Template could not be saved."))}
  finally{setBusy(false)}
 }

 async function saveAutomation(event){
  event.preventDefault();setBusy(true);setError("");setNotice("");
  try{
   const payload={...automation,delay_minutes:Number(automation.delay_minutes),max_attempts:Number(automation.max_attempts)};
   await api.post("/crm/automations",payload);
   setAutomation(automationDefault);
   setNotice("Automation draft saved. It remains inactive until approved.");
   await load();
  }catch(error){setError(messageOf(error,"Automation draft could not be saved."))}
  finally{setBusy(false)}
 }

 return <section className="panel-card crm-admin-tools mt-3">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><h5 className="mb-1">CRM configuration</h5><p className="text-muted small mb-0">Create reusable messages and review automation drafts</p></div>
   <button type="button" className="btn btn-outline-primary btn-sm" disabled={loading} onClick={load}>{loading?"Refreshing…":"Refresh"}</button>
  </div>
  {error&&<div className="alert alert-danger" role="alert">{error}</div>}
  {notice&&<div className="alert alert-success" role="status">{notice}</div>}
  <div className="d-flex gap-2 flex-wrap mb-3">
   <button type="button" className={"btn btn-sm "+(tab==="templates"?"btn-primary":"btn-outline-primary")} onClick={()=>setTab("templates")}>Message templates</button>
   <button type="button" className={"btn btn-sm "+(tab==="automations"?"btn-primary":"btn-outline-primary")} onClick={()=>setTab("automations")}>Automation drafts</button>
  </div>

  {tab==="templates"&&<div className="row g-3">
   <div className="col-12 col-lg-5">
    <form onSubmit={saveTemplate}>
     <h6>Create message template</h6>
     <label className="form-label">Template code</label>
     <input className="form-control mb-2" required maxLength="80" value={template.code} placeholder="WELCOME_CUSTOMER" onChange={e=>setTemplate(v=>({...v,code:e.target.value.toUpperCase().replace(/[^A-Z0-9_-]/g,"_")}))}/>
     <label className="form-label">Template name</label>
     <input className="form-control mb-2" required maxLength="160" value={template.name} onChange={e=>setTemplate(v=>({...v,name:e.target.value}))}/>
     <label className="form-label">Channel</label>
     <select className="form-select mb-2" value={template.channel} onChange={e=>setTemplate(v=>({...v,channel:e.target.value}))}>
      <option value="email">Email</option><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option>
     </select>
     {template.channel==="email"&&<><label className="form-label">Subject</label><input className="form-control mb-2" value={template.subject} onChange={e=>setTemplate(v=>({...v,subject:e.target.value}))}/></>}
     <label className="form-label">Category</label>
     <select className="form-select mb-2" value={template.category} onChange={e=>setTemplate(v=>({...v,category:e.target.value}))}>
      <option value="marketing">Marketing</option><option value="transactional">Transactional</option>
     </select>
     <label className="form-label">Message body</label>
     <textarea className="form-control mb-3" rows="5" required value={template.body} onChange={e=>setTemplate(v=>({...v,body:e.target.value}))} placeholder="Use placeholders such as {{customer_name}} and {{store_name}}."/>
     <button className="btn btn-primary w-100" disabled={busy}>{busy?"Saving…":"Save template"}</button>
    </form>
   </div>
   <div className="col-12 col-lg-7">
    <h6>Saved templates ({templates.length})</h6>
    {templates.map(item=><article className="border rounded-3 p-3 mb-2" key={item.id}>
     <div className="d-flex flex-wrap justify-content-between gap-2"><b>{item.name}</b><span className="badge rounded-pill text-bg-light">{item.channel} · {item.category}</span></div>
     <small className="text-muted">{item.code}{item.subject?" · "+item.subject:""}</small>
     <p className="mb-0 mt-2" style={{whiteSpace:"pre-wrap"}}>{item.body}</p>
    </article>)}
    {!templates.length&&<p className="text-muted">No templates created yet.</p>}
   </div>
  </div>}

  {tab==="automations"&&<div className="row g-3">
   <div className="col-12 col-lg-5">
    <form onSubmit={saveAutomation}>
     <h6>Create automation draft</h6><p className="small text-muted">Automations are created inactive and require approval before activation.</p>
     <label className="form-label">Automation name</label>
     <input className="form-control mb-2" required maxLength="160" value={automation.name} onChange={e=>setAutomation(v=>({...v,name:e.target.value}))}/>
     <label className="form-label">Trigger event</label>
     <select className="form-select mb-2" value={automation.trigger_event} onChange={e=>setAutomation(v=>({...v,trigger_event:e.target.value}))}>
      <option value="lead_created">Lead created</option><option value="lead_followup_due">Lead follow-up due</option><option value="order_created">Order created</option><option value="order_delivered">Order delivered</option><option value="tryon_completed">Virtual Try-On completed</option>
     </select>
     <label className="form-label">Message template</label>
     <select className="form-select mb-2" required value={automation.template_id} onChange={e=>setAutomation(v=>({...v,template_id:e.target.value}))}>
      <option value="">Select a template</option>{templates.map(item=><option key={item.id} value={item.id}>{item.name} · {item.channel}</option>)}
     </select>
     <div className="row g-2">
      <div className="col-6"><label className="form-label">Delay (minutes)</label><input className="form-control" type="number" min="0" max="10080" value={automation.delay_minutes} onChange={e=>setAutomation(v=>({...v,delay_minutes:e.target.value}))}/></div>
      <div className="col-6"><label className="form-label">Maximum attempts</label><input className="form-control" type="number" min="1" max="10" value={automation.max_attempts} onChange={e=>setAutomation(v=>({...v,max_attempts:e.target.value}))}/></div>
     </div>
     <div className="form-check my-3"><input id="crm-automation-hours" className="form-check-input" type="checkbox" checked={automation.working_hours_only} onChange={e=>setAutomation(v=>({...v,working_hours_only:e.target.checked}))}/><label htmlFor="crm-automation-hours" className="form-check-label">Working hours only</label></div>
     <label className="form-label">Stop condition</label><input className="form-control mb-3" value={automation.stop_condition} onChange={e=>setAutomation(v=>({...v,stop_condition:e.target.value}))}/>
     <button className="btn btn-primary w-100" disabled={busy||!templates.length}>{busy?"Saving draft…":"Save automation draft"}</button>
     {!templates.length&&<small className="text-muted d-block mt-2">Create at least one message template before adding an automation.</small>}
    </form>
   </div>
   <div className="col-12 col-lg-7">
    <h6>Automation drafts ({automations.length})</h6>
    {automations.map(item=><article className="border rounded-3 p-3 mb-2" key={item.id}>
     <div className="d-flex justify-content-between flex-wrap gap-2"><b>{item.name}</b><span className="badge rounded-pill text-bg-warning">{item.is_active?"Active":"Draft · approval required"}</span></div>
     <small className="text-muted">{item.trigger_event} · {item.channel} · {item.delay_minutes} minute delay</small>
     <p className="small text-muted mb-0 mt-1">Max attempts: {item.max_attempts} · Working hours only: {item.working_hours_only?"Yes":"No"}</p>
    </article>)}
    {!automations.length&&<p className="text-muted">No automation drafts created yet.</p>}
   </div>
  </div>}
 </section>;
}
