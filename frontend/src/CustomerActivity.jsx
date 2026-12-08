import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {ArrowLeft,Heart,ShoppingCart,History,RefreshCw,Package} from 'lucide-react';

const labels={
 wishlist_added:'Added to wishlist',
 wishlist_removed:'Removed from wishlist',
 cart_added:'Added to cart',
 cart_quantity_updated:'Updated cart quantity',
 cart_removed:'Removed from cart'
};
const icons={wishlist_added:Heart,wishlist_removed:Heart,cart_added:ShoppingCart,cart_quantity_updated:ShoppingCart,cart_removed:ShoppingCart};
export default function CustomerActivity(){
 const [items,setItems]=useState([]),[page,setPage]=useState(1),[total,setTotal]=useState(0),[filter,setFilter]=useState(''),[loading,setLoading]=useState(false),[error,setError]=useState('');
 async function load(next=1){
  setLoading(true);setError('');
  try{
   const {data}=await api.get('/commerce/activity',{params:{page:next,page_size:30,...(filter?{event_type:filter}:{})}});
   setItems(data.items||[]);setPage(data.page||next);setTotal(data.total||0);
  }catch(e){setError(e.response?.data?.detail||'Unable to load your product activity.')}
  finally{setLoading(false)}
 }
 useEffect(()=>{load(1)},[filter]);
 return <main className="container py-4 py-lg-5 mm-history-page">
  <button className="btn btn-link px-0 mb-3" onClick={()=>location.href='/my-orders'}><ArrowLeft size={16}/> Back to my account</button>
  <div className="d-flex flex-wrap align-items-center justify-content-between gap-3 mb-4">
   <div><span className="text-primary small fw-bold text-uppercase">Your account</span><h1 className="fw-bold mb-1">Product activity</h1><p className="text-muted mb-0">Your wishlist and cart activity, including items you later removed.</p></div>
   <button className="btn btn-outline-primary" onClick={()=>load(page)} disabled={loading}><RefreshCw size={15} className={loading?'spin':''}/> Refresh</button>
  </div>
  <div className="d-flex flex-wrap gap-2 mb-3">
   <button className={'btn btn-sm '+(!filter?'btn-primary':'btn-outline-primary')} onClick={()=>setFilter('')}>All activity</button>
   <button className={'btn btn-sm '+(filter.startsWith('wishlist')?'btn-primary':'btn-outline-primary')} onClick={()=>setFilter('wishlist')}>Wishlist</button>
   <button className={'btn btn-sm '+(filter.startsWith('cart')?'btn-primary':'btn-outline-primary')} onClick={()=>setFilter('cart')}>Cart</button>
  </div>
  {error&&<div className="alert alert-danger d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
  <section className="card border-0 shadow-sm p-3 p-lg-4">
   {!items.length&&!loading?<div className="text-center text-muted py-5"><History size={34}/><h5 className="mt-3">No product activity yet</h5><p>Items you add to your wishlist or cart will be saved here.</p></div>:<div className="d-grid gap-2">
    {items.map(item=>{const Icon=icons[item.event_type]||Package;return <article key={item.id} className="d-flex align-items-center gap-3 p-3 rounded-3 border bg-white">
     <span className="d-grid place-items-center rounded-3 p-3" style={{background:'#eef5ff',color:'#175fbd'}}><Icon size={20}/></span>
     <div className="flex-grow-1 min-w-0"><b className="d-block">{labels[item.event_type]||item.event_type.replaceAll('_',' ')}</b><span>{item.product_name}</span><small className="d-block text-muted">{item.sku||'No SKU'}{item.variant_name?' · '+item.variant_name:''} · Qty {item.quantity}</small><small className="d-block text-muted">{new Date(item.created_at).toLocaleString('en-IN')}</small></div>
     <div className="text-end fw-semibold text-primary">{item.unit_price?new Intl.NumberFormat('en-IN',{style:'currency',currency:item.currency||'INR',maximumFractionDigits:2}).format(Number(item.unit_price)):'—'}</div>
    </article>})}
   </div>}
   <div className="d-flex align-items-center justify-content-between border-top mt-3 pt-3"><small className="text-muted">{total} recorded actions</small><div className="d-flex gap-2"><button className="btn btn-sm btn-outline-secondary" disabled={page<=1||loading} onClick={()=>load(page-1)}>Previous</button><button className="btn btn-sm btn-outline-secondary" disabled={page*30>=total||loading} onClick={()=>load(page+1)}>Next</button></div></div>
  </section>
 </main>
}
