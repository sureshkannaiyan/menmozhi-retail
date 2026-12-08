import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {Activity,Camera,RefreshCw,Search,Users,ShoppingCart,Heart,History} from 'lucide-react';

const activityLabel={wishlist_added:'Wishlist add',wishlist_removed:'Wishlist remove',cart_added:'Cart add',cart_quantity_updated:'Cart quantity update',cart_removed:'Cart remove'};
export default function CommerceHistoryWorkspace(){
 const [tab,setTab]=useState('activity'),[rows,setRows]=useState([]),[page,setPage]=useState(1),[total,setTotal]=useState(0),[query,setQuery]=useState(''),[eventType,setEventType]=useState(''),[loading,setLoading]=useState(false),[error,setError]=useState('');
 async function load(next=1){
  setLoading(true);setError('');
  try{
   if(tab==='activity'){
    const {data}=await api.get('/commerce/admin/activity',{params:{page:next,page_size:30,...(eventType?{event_type:eventType}:{}),...(query?{query}:{})}});
    setRows(data.items||[]);setTotal(data.total||0);setPage(data.page||next);
   }else{
    const {data}=await api.get('/tryon/history',{params:{page:next,page_size:20}});
    setRows(data.items||[]);setTotal(data.total||0);setPage(data.page||next);
   }
  }catch(e){setError(e.response?.data?.detail||'Unable to load history.')}
  finally{setLoading(false)}
 }
 useEffect(()=>{load(1)},[tab,eventType]);
 return <section className="panel-card mm-activity-workspace">
  <div className="d-flex justify-content-between align-items-start flex-wrap gap-3 mb-3">
   <div><span className="eyebrow">CUSTOMER JOURNEYS</span><h5 className="mb-1">Commerce activity history</h5><p className="text-muted mb-0 small">Cross-customer wishlist, cart and Virtual Try-On activity.</p></div>
   <button className="btn btn-outline-primary btn-sm" onClick={()=>load(page)} disabled={loading}><RefreshCw size={14}/> Refresh</button>
  </div>
  <div className="d-flex flex-wrap gap-2 mb-3">
   <button className={'btn btn-sm '+(tab==='activity'?'btn-primary':'btn-outline-primary')} onClick={()=>{setTab('activity');setPage(1)}}><Activity size={14}/> Wishlist & cart</button>
   <button className={'btn btn-sm '+(tab==='tryon'?'btn-primary':'btn-outline-primary')} onClick={()=>{setTab('tryon');setPage(1)}}><Camera size={14}/> Try-On history</button>
  </div>
  {tab==='activity'&&<div className="row g-2 mb-3">
   <div className="col-md-5"><div className="input-group"><span className="input-group-text"><Search size={15}/></span><input className="form-control" placeholder="Search customer or product…" value={query} onChange={e=>setQuery(e.target.value)} onKeyDown={e=>e.key==='Enter'&&load(1)}/><button className="btn btn-outline-primary" onClick={()=>load(1)}>Search</button></div></div>
   <div className="col-md-4"><select className="form-select" value={eventType} onChange={e=>setEventType(e.target.value)}><option value="">All actions</option><option value="wishlist_added">Wishlist added</option><option value="wishlist_removed">Wishlist removed</option><option value="cart_added">Cart added</option><option value="cart_quantity_updated">Cart quantity updated</option><option value="cart_removed">Cart removed</option></select></div>
  </div>}
  {error&&<div className="alert alert-danger py-2 d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
  <div className="table-responsive">
   <table className="table align-middle">
    <thead><tr>{tab==='activity'?<><th>Customer</th><th>Action</th><th>Product</th><th>Qty / price</th><th>Date</th></>:<><th>Customer</th><th>Product / source</th><th>Views</th><th>Inputs / outputs</th><th>Status</th><th>Date</th></>}</tr></thead>
    <tbody>{rows.map(row=>tab==='activity'?<tr key={row.id}>
     <td><b>{row.user_name||'Customer'}</b><small className="d-block text-muted">{row.user_email||'—'}</small><small className="d-block text-muted">{row.user_phone||'—'}</small></td>
     <td><span className="badge text-bg-light">{activityLabel[row.event_type]||row.event_type}</span></td>
     <td><b>{row.product_name}</b><small className="d-block text-muted">{row.sku||'—'}{row.variant_name?' · '+row.variant_name:''}</small></td>
     <td>{row.quantity} × {row.unit_price?Number(row.unit_price).toLocaleString('en-IN',{style:'currency',currency:row.currency||'INR'}):'—'}</td>
     <td>{new Date(row.created_at).toLocaleString('en-IN')}</td>
    </tr>:<tr key={row.job_id}>
     <td><b>{row.shopper_name||'Kiosk Guest'}</b><small className="d-block text-muted">{row.shopper_email||'Guest / no email'}</small><small className="d-block text-muted">{row.shopper_phone||'—'}</small></td>
     <td><b>{row.product_name||'In-store garment'}</b></td>
     <td>{(row.selected_views||[]).join(', ')}</td>
     <td>{row.input_image_count||0} / {row.output_image_count||0}</td>
     <td><span className={'badge '+(row.status==='succeeded'?'text-bg-success':row.status==='failed'?'text-bg-danger':'text-bg-warning')}>{row.status}</span></td>
     <td>{row.created_at?new Date(row.created_at).toLocaleString('en-IN'):'—'}</td>
    </tr>)}
    {!rows.length&&<tr><td colSpan={tab==='activity'?5:6} className="text-center text-muted py-5">{loading?'Loading history…':'No matching activity found.'}</td></tr>}</tbody>
   </table>
  </div>
  <div className="d-flex justify-content-between align-items-center"><small className="text-muted">{total} records · page {page}</small><div className="d-flex gap-2"><button className="btn btn-sm btn-outline-secondary" disabled={page<=1||loading} onClick={()=>load(page-1)}>Previous</button><button className="btn btn-sm btn-outline-secondary" disabled={page* (tab==='tryon'?20:30)>=total||loading} onClick={()=>load(page+1)}>Next</button></div></div>
 </section>
}
