import {useEffect,useState} from 'react';
import {api,useAuth} from './store/auth';

function detailOf(error,fallback){
 const detail=error?.response?.data?.detail;
 if(typeof detail==='string')return detail;
 if(detail&&typeof detail==='object')return detail.message||JSON.stringify(detail);
 return fallback;
}

export default function AICreditsWorkspace(){
 const user=useAuth(s=>s.user);
 const isSuper=user?.role==='super_admin';
 const isStaff=user?.role==='end_user';
 const [data,setData]=useState({own_balance:'0',users:[]});
 const [quota,setQuota]=useState({daily_limit:9,client_ceiling:9});
 const [quotaTarget,setQuotaTarget]=useState('');
 const [target,setTarget]=useState('');
 const [amount,setAmount]=useState('');
 const [imageAllocation,setImageAllocation]=useState({input_images:'',output_images:''});
 const [busy,setBusy]=useState(false);
 const [loading,setLoading]=useState(false);
 const [message,setMessage]=useState('');
 const [error,setError]=useState('');

 async function load(){
  setLoading(true);setError('');
  try{
   const {data:wallets}=await api.get('/tryon/admin/credits/wallets');
   const accounts=wallets.users||[];
   const preferredTarget=accounts[0]?.user_id||'';
   setData(wallets);
   setTarget(current=>current&&accounts.some(x=>x.user_id===current)?current:preferredTarget);
   const selectedQuotaTarget=isSuper?(accounts.find(x=>x.user_id===quotaTarget)?.user_id||preferredTarget):'';
   setQuotaTarget(selectedQuotaTarget);
   const {data:overview}=await api.get('/tryon/admin/overview',{params:isSuper&&selectedQuotaTarget?{user_id:selectedQuotaTarget}:{}});
   setQuota(overview.quota||{daily_limit:9,client_ceiling:9});
  }catch(e){setError(detailOf(e,'Unable to load AI credit wallets.'));}
  finally{setLoading(false);}
 }
 useEffect(()=>{load()},[]);

 async function saveQuota(event){
  event.preventDefault();setBusy(true);setError('');setMessage('');
  try{
   const payload=isSuper
    ? {user_id:quotaTarget,client_ceiling:Number(quota.client_ceiling)}
    : {daily_limit:Number(quota.daily_limit)};
   const {data:result}=await api.put('/tryon/admin/settings',payload);
   setQuota(result);
   setMessage(isSuper?'Maximum included Try-On hits updated for the selected retailer/staff account.':'Customer daily Try-On allowance updated.');
  }catch(e){setError(detailOf(e,'Unable to save Try-On hit limits.'));}
  finally{setBusy(false);}
 }

 async function refreshQuotaTarget(nextTarget){
  setQuotaTarget(nextTarget);
  if(!isSuper||!nextTarget)return;
  try{
   const {data:overview}=await api.get('/tryon/admin/overview',{params:{user_id:nextTarget}});
   setQuota(overview.quota||{daily_limit:9,client_ceiling:9});
  }catch(e){setError(detailOf(e,'Unable to load the selected account hit limit.'));}
 }

 async function allocate(event){
  event.preventDefault();setBusy(true);setError('');setMessage('');
  try{
   const {data:result}=await api.post('/tryon/admin/credits/allocate',{user_id:target,credits:amount});
   setMessage(`${result.allocated} AI credit(s) allocated to ${result.recipient}. New recipient balance: ${result.recipient_balance}.`);
   setAmount('');await load();
  }catch(e){setError(detailOf(e,'Credit allocation failed.'));}
  finally{setBusy(false);}
 }
 async function allocateImages(event){
  event.preventDefault();setBusy(true);setError('');setMessage('');
  try{
   const {data:result}=await api.post('/tryon/admin/credits/allocate-images',{user_id:target,input_images:Number(imageAllocation.input_images||0),output_images:Number(imageAllocation.output_images||0)});
   setMessage(`${result.input_images_balance} input and ${result.output_images_balance} output images are now available for ${result.recipient}.`);
   setImageAllocation({input_images:'',output_images:''});await load();
  }catch(e){setError(detailOf(e,'Image credit allocation failed.'));}
  finally{setBusy(false);}
 }

 const eligible=(data.users||[]).filter(x=>isSuper?(['admin','end_user'].includes(x.role)||(x.role==='super_admin'&&x.email===user?.email)):x.role==='customer');
 return <div className="content-area">
  <div className="welcome-row"><div><h3>Virtual Try-On AI Credits</h3><p>{isSuper?'Provision platform credits to retailer admin and staff accounts.':'Transfer available retailer credits to customer accounts.'}</p></div><button className="btn btn-outline-primary" onClick={load} disabled={loading}>{loading?'Refreshing…':'Refresh balances'}</button></div>
  {error&&<div className="alert alert-danger d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
  {message&&<div className="alert alert-success d-flex align-items-center justify-content-between gap-2" role="status"><span>{message}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss message" onClick={()=>setMessage('')}/></div>}
  <div className="panel-card mb-3">
   <small className="text-muted">Your available AI credit balance</small>
   <div className="display-5 fw-bold">{Number(data.own_balance||0).toLocaleString('en-IN')}</div>
   <small className="text-muted">{isSuper?'Super Admin platform allocations are not deducted from this wallet. You can allocate credits to your own account when using Super Admin Virtual Try-On.':'Your wallet is the source for customer allocations. A transfer reduces this balance and increases the selected customer balance.'}</small>
  </div>
  <div className="row g-3 mb-3"><div className="col-md-6"><div className="metric-card h-100"><div className="metric-title">Input image credits</div><div className="metric-value">{Number(data.own_input_images_balance||0).toLocaleString('en-IN')}</div></div></div><div className="col-md-6"><div className="metric-card h-100"><div className="metric-title">Output image credits</div><div className="metric-value">{Number(data.own_output_images_balance||0).toLocaleString('en-IN')}</div></div></div></div>
  {!isStaff&&<div className="panel-card mb-3">
   <h5>How Virtual Try-On credits work</h5>
   <p className="mb-2">Customer accounts receive <b>{Number(quota.daily_limit??9).toLocaleString('en-IN')} included Try-On hits per day</b>, up to the ceiling set by Super Admin.</p>
   <p className="mb-2">After the included hits are used, additional generated views consume AI credits allocated by the retailer Admin or authorised staff.</p>
   <p className="mb-0">Retailer Admin and staff use the AI-credit balance provisioned by Super Admin from their first generated view. Failed generations are refunded automatically.</p>
  </div>}
  <div className="panel-card mb-3">
   <h5>{isSuper?'Configure retailer/staff Try-On allowance':'Configure customer Try-On allowance'}</h5>
   {isSuper
    ? <form onSubmit={saveQuota} className="row g-3 align-items-end">
       <div className="col-12 col-lg-8"><label className="form-label">Retailer Admin / staff account</label><select className="form-select" required value={quotaTarget} onChange={e=>refreshQuotaTarget(e.target.value)}><option value="">Select account</option>{(data.users||[]).filter(x=>['admin','end_user'].includes(x.role)).map(x=><option key={x.user_id} value={x.user_id}>{x.name} · {x.email} · {x.role}</option>)}</select></div>
       <div className="col-8 col-lg-2"><label className="form-label">Maximum hits/day</label><input className="form-control" type="number" min="0" max="50000" step="1" required value={quota.client_ceiling??9} onChange={e=>setQuota(v=>({...v,client_ceiling:e.target.value}))}/></div>
       <div className="col-4 col-lg-2"><button className="btn btn-primary w-100" disabled={busy||!quotaTarget}>{busy?'Saving…':'Save limit'}</button></div>
      </form>
    : <form onSubmit={saveQuota} className="row g-3 align-items-end">
       <div className="col-8 col-lg-4"><label className="form-label">Customer included hits/day</label><input className="form-control" type="number" min="0" max={Number(quota.client_ceiling||0)} step="1" required value={quota.daily_limit??9} onChange={e=>setQuota(v=>({...v,daily_limit:e.target.value}))}/></div>
       <div className="col-4 col-lg-2"><button className="btn btn-primary w-100" disabled={busy}>{busy?'Saving…':'Save limit'}</button></div>
       <div className="col-12 col-lg-6"><small className="text-muted">Super Admin has set your maximum at {Number(quota.client_ceiling||0).toLocaleString('en-IN')} hits per customer per day. You can lower or raise your daily allowance within that limit.</small></div>
      </form>}
   <small className="text-muted d-block mt-2">Included hits are deducted when a Try-On job succeeds. Additional views use the account's AI-credit wallet. Super Admin controls the maximum available limit for each retailer/staff account.</small>
  </div>
  <div className="panel-card mb-3">
   <h5>{isSuper?'Allocate platform credits to retailer accounts':'Allocate credits to customers'}</h5>
   {isSuper?<p className="text-muted small">Choose the retailer Admin or authorised staff account that will manage customer credit allocation. You can also allocate credits to your own Super Admin account.</p>:!isStaff&&<p className="text-muted small">This transfer uses your own retailer wallet. When your balance is insufficient, ask the Super Admin to allocate credits to your Admin/Staff account first; then return here to distribute them to customers.</p>}
   <form onSubmit={allocate} className="row g-3 align-items-end">
    <div className="col-12 col-lg-7"><label className="form-label">{isSuper?'Admin / Staff account':'Customer account'}</label><select className="form-select" required value={target} onChange={e=>setTarget(e.target.value)}><option value="">Select account</option>{eligible.map(x=><option key={x.user_id} value={x.user_id}>{x.name} · {x.email} · {x.role}</option>)}</select></div>
    <div className="col-12 col-sm-6 col-lg-3"><label className="form-label">Credits to allocate</label><input className="form-control" type="number" min="1" max="1000000" step="1" required value={amount} onChange={e=>setAmount(e.target.value)} placeholder="e.g. 100"/></div>
    <div className="col-12 col-sm-6 col-lg-2"><button className="btn btn-primary w-100" disabled={busy||!target||!amount}>{busy?'Allocating…':'Allocate'}</button></div>
   </form>
  </div>
  <div className="panel-card mb-3">
   <h5>{isSuper?'Allocate image credits to retailer accounts':'Allocate image credits to customers'}</h5>
   <p className="text-muted small">Input and output image balances are transferred independently. Retailer transfers are deducted from your corresponding wallet balances; Super Admin allocations are platform-issued.</p>
   <form onSubmit={allocateImages} className="row g-3 align-items-end">
    <div className="col-12 col-lg-6"><label className="form-label">Recipient account</label><select className="form-select" required value={target} onChange={e=>setTarget(e.target.value)}><option value="">Select account</option>{eligible.map(x=><option key={x.user_id} value={x.user_id}>{x.name} · {x.email} · {x.role}</option>)}</select></div>
    <div className="col-6 col-lg-2"><label className="form-label">Input images</label><input className="form-control" type="number" min="0" step="1" value={imageAllocation.input_images} onChange={e=>setImageAllocation(v=>({...v,input_images:e.target.value}))}/></div>
    <div className="col-6 col-lg-2"><label className="form-label">Output images</label><input className="form-control" type="number" min="0" step="1" value={imageAllocation.output_images} onChange={e=>setImageAllocation(v=>({...v,output_images:e.target.value}))}/></div>
    <div className="col-12 col-lg-2"><button className="btn btn-outline-primary w-100" disabled={busy||!target||(!Number(imageAllocation.input_images)&&!Number(imageAllocation.output_images))}>Allocate images</button></div>
   </form>
  </div>
  <div className="panel-card">
   <h5>{isSuper?'Retailer and staff balances':'Customer balances'}</h5>
   <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th className="text-end">AI credits</th><th className="text-end">Input images</th><th className="text-end">Output images</th></tr></thead><tbody>
    {eligible.map(x=><tr key={x.user_id}><td>{x.name||'—'}</td><td>{x.email}</td><td>{x.role}</td><td className="text-end fw-semibold">{Number(x.balance||0).toLocaleString('en-IN')}</td><td className="text-end">{Number(x.input_images_balance||0).toLocaleString('en-IN')}</td><td className="text-end">{Number(x.output_images_balance||0).toLocaleString('en-IN')}</td></tr>)}
    {!eligible.length&&<tr><td colSpan="6" className="text-center text-muted py-4">No eligible accounts are available for your role.</td></tr>}
   </tbody></table></div>
  </div>
 </div>;
}
