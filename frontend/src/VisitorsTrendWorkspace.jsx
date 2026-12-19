import {useEffect,useState} from 'react';
import {api,useAuth} from './store/auth';
import {Activity,CalendarDays,Monitor,RefreshCw,Smartphone,Tablet,Tv,MonitorPlay} from 'lucide-react';

const DEVICES=[
 {value:'',label:'All devices'},
 {value:'desktop',label:'Desktop'},
 {value:'mobile',label:'Mobile'},
 {value:'tablet',label:'Tablet'},
 {value:'smart_tv',label:'Smart TV'},
 {value:'kiosk',label:'Kiosk'},
];
const dateText=value=>value?new Date(value).toLocaleString('en-IN',{dateStyle:'medium',timeStyle:'short'}):'—';
const durationText=value=>{
 const n=Math.max(0,Number(value||0));
 const h=Math.floor(n/3600),m=Math.floor((n%3600)/60),s=n%60;
 return h?(`${h}h ${m}m`):m?(`${m}m ${s}s`):(`${s}s`);
};
const deviceIcon=type=>type==='mobile'?Smartphone:type==='tablet'?Tablet:type==='smart_tv'?Tv:type==='kiosk'?MonitorPlay:Monitor;

export default function VisitorsTrendWorkspace(){
 const currentUser=useAuth(s=>s.user);
 const [listingData,setListingData]=useState(null),[listingLoading,setListingLoading]=useState(false),[listingError,setListingError]=useState('');
 const [revealingId,setRevealingId]=useState(''),[contactError,setContactError]=useState('');
 const [data,setData]=useState(null);
 const [start,setStart]=useState(new Date(Date.now()-29*86400000).toISOString().slice(0,10));
 const [end,setEnd]=useState(new Date().toISOString().slice(0,10));
 const [device,setDevice]=useState('');
 const [page,setPage]=useState(1);
 const [loading,setLoading]=useState(false);
 const [error,setError]=useState('');

 async function load(nextPage=1){
  setLoading(true);setError('');
  try{
   const params={start,end,page:nextPage,page_size:25,device_type:device||undefined};
   const {data:response}=await api.get('/analytics/visitors',{params});
   setData(response);setPage(response.page||nextPage);
  }catch(e){setError(e.response?.data?.detail||'Unable to load visitor analytics.');}
  finally{setLoading(false);}
 }
 async function unlockCustomerContact(viewerUserId){
  setRevealingId(viewerUserId);setContactError('');
  try{
   const {data:order}=await api.post('/marketplace/provider/contact-reveal/order',{viewer_user_id:viewerUserId});
   if(order.already_unlocked){await loadListingAnalytics();setRevealingId('');return}
   if(!window.Razorpay){
    await new Promise((resolve,reject)=>{
     const existing=document.querySelector('script[data-menmozhi-razorpay]');
     if(existing){existing.addEventListener('load',resolve,{once:true});existing.addEventListener('error',reject,{once:true});return}
     const script=document.createElement('script');script.src='https://checkout.razorpay.com/v1/checkout.js';script.async=true;script.dataset.menmozhiRazorpay='true';script.onload=resolve;script.onerror=reject;document.body.appendChild(script);
    });
   }
   if(!window.Razorpay)throw new Error('Razorpay checkout could not be loaded.');
   const checkout=new window.Razorpay({
    key:order.razorpay.key_id,order_id:order.razorpay.order_id,amount:order.razorpay.amount,currency:'INR',
    name:'Menmozhi Marketplace',description:'Customer contact reveal · ₹9',
    handler:async response=>{
     try{await api.post('/marketplace/provider/contact-reveal/verify',{purchase_event_id:order.purchase_event_id,razorpay_payment_id:response.razorpay_payment_id,razorpay_signature:response.razorpay_signature});await loadListingAnalytics()}
     catch(e){setContactError(e.response?.data?.detail||'Payment could not be verified. The contact remains locked.')}
     finally{setRevealingId('')}
    },
    modal:{ondismiss:()=>setRevealingId('')},
    theme:{color:'#1769c2'},
   });
   checkout.on('payment.failed',response=>{setContactError(response.error?.description||'Payment failed. The contact remains locked.');setRevealingId('')});
   checkout.open();
  }catch(e){setContactError(e.response?.data?.detail||e.message||'Unable to start contact unlock payment.');setRevealingId('')}
 }
 async function loadListingAnalytics(){
  if(!currentUser||currentUser.role==='super_admin')return;
  setListingLoading(true);setListingError('');
  try{const {data:response}=await api.get('/marketplace/provider/listing-analytics',{params:{start_date:start,end_date:end}});setListingData(response)}
  catch(e){setListingError(e.response?.data?.detail||'Unable to load product and service listing views.')}
  finally{setListingLoading(false)}
 }
 useEffect(()=>{load(1)},[start,end,device]);
 useEffect(()=>{loadListingAnalytics()},[start,end,currentUser?.id,currentUser?.role]);

 const max=Math.max(1,...(data?.trend||[]).map(x=>x.sessions));
 const devices=data?.device_breakdown||[];
 return <div className="visitors-trend-workspace">
  <div className="welcome-row"><div><span className="visitors-eyebrow"><Activity size={15}/> DEVICE & VISITOR ANALYTICS</span><h3>Visitors Trend</h3><p>Login activity, devices, session duration and source IP for this retailer deployment.</p></div><button className="btn btn-outline-primary" type="button" onClick={()=>load(page)} disabled={loading}><RefreshCw size={15} className={loading?'spin':''}/> Refresh</button></div>
  <div className="panel-card visitors-filter-panel"><div className="row g-3 align-items-end">
   <div className="col-md-4"><label>From date</label><input type="date" className="form-control" value={start} max={end} onChange={e=>setStart(e.target.value)}/></div>
   <div className="col-md-4"><label>To date</label><input type="date" className="form-control" value={end} min={start} onChange={e=>setEnd(e.target.value)}/></div>
   <div className="col-md-4"><label>Device type</label><select className="form-select" value={device} onChange={e=>setDevice(e.target.value)}>{DEVICES.map(x=><option key={x.value} value={x.value}>{x.label}</option>)}</select></div>
  </div></div>
  {error&&<div className="alert alert-danger">{error}</div>}
  <div className="row g-3 mb-3">
   {[['Total sessions',data?.total_sessions??'—','Logins in selected period'],['Active sessions',data?.active_sessions??'—','Seen in the last five minutes'],['Devices recorded',devices.length,'Device categories with sessions']].map(([label,value,sub])=><div className="col-md-4" key={label}><div className="metric-card"><div className="metric-title">{label}</div><div className="metric-value">{value}</div><div className="metric-sub">{sub}</div></div></div>)}
  </div>
  {currentUser?.role!=='super_admin'&&<section className="panel-card visitors-sessions-card mb-3">
   <div className="visitors-panel-heading"><div><h5>Product & service listing visitors</h5><p>Unique visitors are counted once per listing within the 24-hour deduplication window.</p></div><button type="button" className="btn btn-sm btn-outline-primary" onClick={loadListingAnalytics} disabled={listingLoading}><RefreshCw size={14} className={listingLoading?'spin':''}/> Refresh</button></div>
   {listingError&&<div className="alert alert-danger py-2">{listingError}</div>}
   <div className="row g-3 mb-3">
    {[['Listing views',listingData?.total_views??'—'],['Unique visitors',listingData?.unique_visitors??'—'],['Product listings',listingData?.product_listings??'—'],['Service listings',listingData?.service_listings??'—']].map(([label,value])=><div className="col-6 col-lg-3" key={label}><div className="metric-card"><div className="metric-title">{label}</div><div className="metric-value">{value}</div></div></div>)}
   </div>
   <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Listing</th><th>Type</th><th>Total views</th><th>Unique visitors</th></tr></thead><tbody>
    {(listingData?.listings||[]).map(item=><tr key={item.listing_type+':'+item.listing_id}><td><b>{item.listing_name}</b></td><td>{item.listing_type==='product'?'Product':'Service'}</td><td>{item.views}</td><td><b>{item.unique_visitors}</b></td></tr>)}
    {!listingData?.listings?.length&&<tr><td colSpan="4" className="text-center text-muted py-4">{listingLoading?'Loading listing analytics…':'No listing views recorded for this period yet.'}</td></tr>}
   </tbody></table></div>
   <div className="mt-4"><div className="visitors-panel-heading"><div><h5>Customer contact requests</h5><p>Phone numbers are hidden until the customer opts in and you complete the ₹9 payment for that customer.</p></div></div>
    {contactError&&<div className="alert alert-danger py-2">{contactError}</div>}
    <div className="table-responsive"><table className="table align-middle"><thead><tr><th>Customer</th><th>Listing visits</th><th>Last seen</th><th>Contact number</th><th>Action</th></tr></thead><tbody>
     {(listingData?.visitors||[]).map(visitor=><tr key={visitor.user_id}><td><b>{visitor.name}</b></td><td>{visitor.visits}</td><td>{dateText(visitor.last_seen_at)}</td><td>{visitor.phone||visitor.phone_masked||'Not provided'}</td><td>{visitor.phone?<span className="status-chip">Unlocked</span>:visitor.contact_consent?<button type="button" className="btn btn-sm btn-outline-primary" disabled={revealingId===visitor.user_id} onClick={()=>unlockCustomerContact(visitor.user_id)}>{revealingId===visitor.user_id?'Processing…':'Unlock · ₹9'}</button>:<small className="text-muted">Customer opt-in required</small>}</td></tr>)}
     {!listingData?.visitors?.length&&<tr><td colSpan="5" className="text-center text-muted py-3">No signed-in customer visitors recorded for this period.</td></tr>}
    </tbody></table></div>
   </div>
  </section>}
  <div className="row g-3 mb-3">
   <div className="col-lg-8"><div className="panel-card visitors-chart-card"><div className="visitors-panel-heading"><div><h5>Daily visitor trend</h5><p>Successful logins grouped by login date</p></div><CalendarDays size={19}/></div>
    <div className="visitors-bars">{(data?.trend||[]).map(point=><div className="visitors-bar-column" key={point.date} title={`${point.date}: ${point.sessions} logins`}><b>{point.sessions}</b><i style={{height:`${Math.max(4,(point.sessions/max)*100)}%`}}/><small>{new Date(point.date+'T00:00:00').toLocaleDateString('en-IN',{day:'2-digit',month:'short'})}</small></div>)}{!data?.trend?.length&&<div className="visitors-empty">No login activity for this date range.</div>}</div>
   </div></div>
   <div className="col-lg-4"><div className="panel-card visitors-device-card"><div className="visitors-panel-heading"><div><h5>Device breakdown</h5><p>Devices used to sign in</p></div><Monitor size={19}/></div>
    {devices.map(item=>{const Icon=deviceIcon(item.device_type);return <div className="visitors-device-line" key={item.device_type}><span className="visitors-device-icon"><Icon size={16}/></span><b>{item.device_type.replace('_',' ')}</b><strong>{item.sessions}</strong></div>})}
    {!devices.length&&<div className="visitors-empty">No devices recorded.</div>}
   </div></div>
  </div>
  <div className="panel-card visitors-sessions-card">
   <div className="visitors-panel-heading"><div><h5>Login and visitor sessions</h5><p>Device, source IP, login time and session duration</p></div><span className="status-chip">{data?.total_sessions??0} sessions</span></div>
   <div className="table-responsive"><table className="table align-middle visitors-table"><thead><tr><th>User</th><th>Role</th><th>Device</th><th>IP address</th><th>Login time</th><th>Last activity</th><th>Duration</th><th>Status</th></tr></thead><tbody>
    {(data?.items||[]).map(row=>{const Icon=deviceIcon(row.device_type);return <tr key={row.session_id}><td><b>{row.name||"Customer"}</b></td><td>{row.role?.replace('_',' ')}</td><td><span className="visitors-device-cell"><Icon size={15}/>{row.device_type?.replace('_',' ')||row.device||'Desktop'}</span></td><td><code>{row.ip_address||'—'}</code></td><td>{dateText(row.login_at)}</td><td>{dateText(row.last_seen_at)}</td><td><b>{durationText(row.duration_seconds)}</b></td><td><span className={`status-chip ${row.is_active?'':'muted-chip'}`}>{row.is_active?'Active':row.logout_at?'Logged out':'Expired / inactive'}</span></td></tr>})}
    {!data?.items?.length&&<tr><td colSpan="8" className="text-center text-muted py-4">{loading?'Loading sessions…':'No login sessions found for this filter.'}</td></tr>}
   </tbody></table></div>
   <div className="visitors-pagination"><span>Page {page} of {Math.max(1,data?.pages||1)} · {data?.total_sessions||0} sessions</span><div><button type="button" className="btn btn-sm btn-outline-secondary" disabled={page<=1||loading} onClick={()=>load(page-1)}>Previous</button><button type="button" className="btn btn-sm btn-outline-secondary" disabled={page>=(data?.pages||1)||loading} onClick={()=>load(page+1)}>Next</button></div></div>
   <small className="visitors-privacy-note">{data?.privacy_note||'IP addresses are restricted to authorised administrators.'}</small>
  </div>
 </div>;
}
