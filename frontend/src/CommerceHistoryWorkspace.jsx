import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {
 Activity,Camera,RefreshCw,Search,Users,ShoppingCart,Heart,History,
 MousePointerClick,CheckCircle2,AlertTriangle,CreditCard,Wallet
} from 'lucide-react';

const activityLabel={
 tryon_clicked:'Virtual Try-On clicked',
 wishlist_added:'Added to wishlist',
 wishlist_removed:'Removed from wishlist',
 cart_added:'Added to cart',
 cart_quantity_updated:'Updated cart quantity',
 cart_removed:'Removed from cart',
 checkout_started:'Checkout started',
 cod_opted:'Cash on Delivery opted',
 payment_failed:'Payment failed',
 payment_abandoned:'Payment window closed',
 purchase_succeeded:'Purchase successful',
};
const today=new Date().toISOString().slice(0,10);
const thirtyDaysAgo=new Date(Date.now()-30*86400000).toISOString().slice(0,10);
const money=value=>value==null?'—':new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2}).format(Number(value||0));

export default function CommerceHistoryWorkspace({tryonOnly=false}){
 const [tab,setTab]=useState(tryonOnly?'tryon':'activity');
 const [rows,setRows]=useState([]);
 const [summary,setSummary]=useState({});
 const [page,setPage]=useState(1);
 const [total,setTotal]=useState(0);
 const [query,setQuery]=useState('');
 const [eventType,setEventType]=useState('');
 const [startDate,setStartDate]=useState(tryonOnly?'':thirtyDaysAgo);
 const [endDate,setEndDate]=useState(today);
 const [loading,setLoading]=useState(false);
 const [error,setError]=useState('');

 async function load(next=1){
  setLoading(true);setError('');
  try{
   if(tab==='activity'){
    const params={page:next,page_size:30,start_date:startDate,end_date:endDate};
    if(eventType)params.event_type=eventType;
    if(query.trim())params.query=query.trim();
    const {data}=await api.get('/commerce/admin/activity',{params});
    setRows(data.items||[]);
    setSummary(data.summary||{});
    setTotal(data.total||0);
    setPage(data.page||next);
   }else{
    const {data}=await api.get('/tryon/history',{params:{page:next,page_size:20,start_date:startDate||undefined,end_date:endDate||undefined}});
    setRows(data.items||[]);
    setSummary({});
    setTotal(data.total||0);
    setPage(data.page||next);
   }
  }catch(e){setError(e.response?.data?.detail||'Unable to load customer activity.')}
  finally{setLoading(false)}
 }
 useEffect(()=>{setPage(1);load(1)},[tab,eventType]);

 const metrics=[
  {label:'Tracked events',value:summary.total_events??0,icon:Activity},
  {label:'Identified customers',value:summary.unique_customers??0,icon:Users},
  {label:'Try-On clicks',value:summary.tryon_clicks??0,icon:MousePointerClick},
  {label:'Wishlist adds',value:summary.wishlist_adds??0,icon:Heart},
  {label:'Checkout started',value:summary.checkout_started??0,icon:ShoppingCart},
  {label:'COD opted',value:summary.cod_opted??0,icon:Wallet},
  {label:'Successful purchases',value:summary.purchases_succeeded??0,icon:CheckCircle2},
  {label:'Payment failures',value:summary.payment_failures??0,icon:AlertTriangle},
  {label:'Abandoned payments',value:summary.payment_abandoned??0,icon:CreditCard},
 ];
 return <section className="panel-card mm-activity-workspace">
  <div className="d-flex justify-content-between align-items-start flex-wrap gap-3 mb-3">
   <div>
    <span className="eyebrow">CUSTOMER JOURNEYS</span>
    <h5 className="mb-1">{tryonOnly?'My Virtual Try-On history':'Customer leads & conversion tracker'}</h5>
    <p className="text-muted mb-0 small">{tryonOnly?'Review your previous Virtual Try-On generations and their results.':'Track product interest, Virtual Try-On, wishlist, checkout, COD and payment outcomes with customer contact details.'}</p>
   </div>
   <button className="btn btn-outline-primary btn-sm" onClick={()=>load(page)} disabled={loading}><RefreshCw size={14}/> Refresh</button>
  </div>
  <div className="d-flex flex-wrap gap-2 mb-3">
   {!tryonOnly&&<button className={'btn btn-sm '+(tab==='activity'?'btn-primary':'btn-outline-primary')} onClick={()=>{setTab('activity');setPage(1)}}><Activity size={14}/> Customer activity</button>}
   <button className={'btn btn-sm '+(tab==='tryon'?'btn-primary':'btn-outline-primary')} onClick={()=>{setTab('tryon');setPage(1)}}><Camera size={14}/> Try-On generation history</button>
  </div>
  <div className="row g-2 align-items-end mb-3">
   <div className="col-6 col-md-3">
    <label className="form-label small mb-1">From</label>
    <input type="date" className="form-control form-control-sm" value={startDate} max={endDate||undefined} onChange={e=>setStartDate(e.target.value)}/>
   </div>
   <div className="col-6 col-md-3">
    <label className="form-label small mb-1">To</label>
    <input type="date" className="form-control form-control-sm" value={endDate} min={startDate||undefined} onChange={e=>setEndDate(e.target.value)}/>
   </div>
   {tab==='activity'&&<>
    <div className="col-md-3">
     <label className="form-label small mb-1">Activity type</label>
     <select className="form-select form-select-sm" value={eventType} onChange={e=>setEventType(e.target.value)}>
      <option value="">All customer actions</option>
      <option value="tryon_clicked">Virtual Try-On clicked</option>
      <option value="wishlist_added">Wishlist added</option>
      <option value="wishlist_removed">Wishlist removed</option>
      <option value="cart_added">Added to cart</option>
      <option value="cart_quantity_updated">Cart quantity updated</option>
      <option value="cart_removed">Removed from cart</option>
      <option value="checkout_started">Checkout started</option>
      <option value="cod_opted">Cash on Delivery opted</option>
      <option value="payment_failed">Payment failed</option>
      <option value="payment_abandoned">Payment abandoned</option>
      <option value="purchase_succeeded">Successful purchase</option>
     </select>
    </div>
    <div className="col-md-3">
     <label className="form-label small mb-1">Find customer / product</label>
     <div className="input-group input-group-sm">
      <span className="input-group-text"><Search size={14}/></span>
      <input className="form-control" placeholder="Name, email, phone, order or product" value={query} onChange={e=>setQuery(e.target.value)} onKeyDown={e=>e.key==='Enter'&&load(1)}/>
      <button className="btn btn-outline-primary" onClick={()=>load(1)} disabled={loading}>Search</button>
     </div>
    </div>
   </>}
   <div className="col-12 d-flex justify-content-end">
    <button className="btn btn-sm btn-primary" onClick={()=>load(1)} disabled={loading}>Apply filters</button>
   </div>
  </div>
  {error&&<div className="alert alert-danger py-2 d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
  {tab==='activity'&&<div className="row g-2 mb-3">
   {metrics.map(item=>{const Icon=item.icon;return <div className="col-6 col-md-4 col-xl-3" key={item.label}><div className="metric-card h-100"><div className="d-flex justify-content-between align-items-center gap-2"><div className="metric-title">{item.label}</div><Icon size={16} className="text-primary"/></div><div className="metric-value">{item.value}</div></div></div>})}
  </div>}
  <div className="table-responsive">
   <table className="table align-middle">
    <thead><tr>{tab==='activity'?<><th>Customer contact</th><th>Action</th><th>Product / order</th><th>Order details</th><th>Accessed at</th></>:<><th>Customer</th><th>Product / source</th><th>Views</th><th>Inputs / outputs</th><th>Status</th><th>Date</th></>}</tr></thead>
    <tbody>{rows.map(row=>tab==='activity'?<tr key={row.id}>
     <td>
      <b>{row.extra_data?.contact_name||row.user_name||'Customer'}</b>
      {row.user_email?.endsWith('@guest.menmozhi.invalid')?<small className="d-block text-muted">Guest session · no email provided</small>:<small className="d-block text-muted">{row.user_email||'No email on account'}</small>}
      <small className="d-block text-muted">{row.user_phone||row.extra_data?.contact_phone||'No phone on account'}</small>
     </td>
     <td><span className="badge text-bg-light">{activityLabel[row.event_type]||row.event_type?.replaceAll('_',' ')}</span></td>
     <td><b>{row.product_name||'—'}</b><small className="d-block text-muted">{row.sku||row.extra_data?.products?.map(p=>p.sku).filter(Boolean).join(', ')||'—'}</small>{row.extra_data?.products?.length>0&&<small className="d-block text-muted">{row.extra_data.products.map(p=>p.name).join(', ')}</small>}</td>
     <td>{row.extra_data?.order_number?<><b>{row.extra_data.order_number}</b><small className="d-block text-muted">{String(row.extra_data.payment_method||'').toUpperCase()} · {money(row.extra_data.order_total)}</small></>:row.event_type==='tryon_clicked'?<small className="text-muted">Product Try-On entry</small>:<>{row.quantity||1} × {row.unit_price?money(row.unit_price):'—'}</>}</td>
     <td>{new Date(row.created_at).toLocaleString('en-IN')}</td>
    </tr>:<tr key={row.job_id}>
     <td><b>{row.shopper_name||'Kiosk Guest'}</b><small className="d-block text-muted">{row.shopper_email?.endsWith('@guest.menmozhi.invalid')?'Guest session · no email provided':row.shopper_email||'Guest / no email'}</small><small className="d-block text-muted">{row.shopper_phone||'—'}</small></td>
     <td><b>{row.product_name||'In-store garment'}</b></td>
     <td>{(row.selected_views||[]).join(', ')}</td>
     <td>{row.input_image_count||0} / {row.output_image_count||0}</td>
     <td><span className={'badge '+(row.status==='succeeded'?'text-bg-success':row.status==='failed'?'text-bg-danger':'text-bg-warning')}>{row.status}</span></td>
     <td>{row.created_at?new Date(row.created_at).toLocaleString('en-IN'):'—'}</td>
    </tr>)}
    {!rows.length&&<tr><td colSpan={tab==='activity'?5:6} className="text-center text-muted py-5">{loading?'Loading customer journeys…':'No matching customer activity found for this date range.'}</td></tr>}</tbody>
   </table>
  </div>
  <div className="d-flex justify-content-between align-items-center gap-2 flex-wrap">
   <small className="text-muted">{total} records · page {page}</small>
   <div className="d-flex gap-2">
    <button className="btn btn-sm btn-outline-secondary" disabled={page<=1||loading} onClick={()=>load(page-1)}>Previous</button>
    <button className="btn btn-sm btn-outline-secondary" disabled={page*(tab==='tryon'?20:30)>=total||loading} onClick={()=>load(page+1)}>Next</button>
   </div>
  </div>
 </section>
}
