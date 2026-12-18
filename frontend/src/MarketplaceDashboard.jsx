import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {productImageUrl} from './utils/productMedia';
import {ArrowRight,Briefcase,RefreshCw,ShoppingBag,Store,ShoppingCart,Sparkles,Zap} from 'lucide-react';

const money=(value,currency='INR')=>new Intl.NumberFormat('en-IN',{style:'currency',currency,maximumFractionDigits:0}).format(Number(value||0));

export default function MarketplaceDashboard(){
 const [data,setData]=useState({products:[],services:[],counts:{products:0,services:0}});
 const [loading,setLoading]=useState(true),[toastTimer,setToastTimer]=useState(null),[error,setError]=useState(''),[action,setAction]=useState(''),[notice,setNotice]=useState('');
 useEffect(()=>{
  let active=true;
  api.get('/marketplace/home-feed',{params:{listing_type:'all',page:1,page_size:8}})
   .then(({data})=>{if(active)setData(data)})
   .catch(error=>{if(active)setError(error.response?.data?.detail||'Unable to load marketplace listings.')})
   .finally(()=>{if(active)setLoading(false)});
  return()=>{active=false};
 },[]);
 const products=data.products||[],services=data.services||[];
 async function purchase(item,buyNow=false){if(action)return;setAction(item.id);setNotice('');try{await api.post('/commerce/cart/items',{product_id:item.id,quantity:1,tenant_slug:item.store.slug});if(buyNow){window.location.href='/checkout?tenant='+encodeURIComponent(item.store.slug)}else{setNotice(`${item.name} added to cart.`);if(toastTimer)clearTimeout(toastTimer);setToastTimer(setTimeout(()=>setNotice(''),2600))}}catch(error){setNotice(error.response?.data?.detail||'Unable to add this product to your cart.')}finally{setAction('')}}
 return <section className="panel-card mb-4 mm-dashboard-marketplace">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><span className="eyebrow">MENMOZHI MARKETPLACE</span><h4 className="mb-1">Discover products & services</h4><p className="text-muted mb-0">Explore products and services from participating retailers.</p></div>
   <a className="btn btn-outline-primary btn-sm" href="/shop">Explore marketplace <ArrowRight size={15}/></a>
  </div>
  {error&&<div className="alert alert-warning py-2">{error}</div>}{notice&&<div className="mm-cart-added-toast" role="status" aria-live="polite"><ShoppingCart size={17}/><span>{notice}</span></div>}
  {loading?<div className="text-muted py-3"><RefreshCw size={16} className="spin me-2"/>Loading marketplace listings…</div>:<>
   <div className="d-flex align-items-center justify-content-between mb-2"><h5 className="mb-0"><ShoppingBag size={17} className="me-2"/>Latest products</h5><small className="text-muted">{data.counts?.products||0} available</small></div>
   <div className="row g-3 mb-4">
    {products.map(item=><div className="col-6 col-md-4 col-xl-3" key={item.id}><article className="h-100 d-flex flex-column border rounded-4 overflow-hidden shadow-sm mm-retailer-product-tile">
     <a href={'/shop/'+encodeURIComponent(item.store.slug)+'?product_id='+encodeURIComponent(item.id)} className="mm-dashboard-product-image">{item.image_url?<img src={productImageUrl(item.image_url)} alt={item.name} style={{width:'100%',height:'100%',objectFit:'contain',objectPosition:'center'}}/>:<Store size={30} className="text-muted"/>}</a>
     <div className="mm-dashboard-product-info"><b className="mm-dashboard-product-name">{item.name}</b><strong className="mm-dashboard-product-price">{money(item.price,item.currency)}</strong><small className={item.in_stock?"mm-dashboard-stock-ok":"mm-dashboard-stock-no"}>{item.in_stock?`Available · ${item.available_stock} in stock`:"Currently unavailable"}</small><a className="mm-dashboard-card-cta" href={'/shop/'+encodeURIComponent(item.store.slug)+'?product_id='+encodeURIComponent(item.id)}>View details <ArrowRight size={14}/></a><div className="mm-dashboard-purchase-actions"><button type="button" disabled={!item.in_stock||action===item.id} onClick={()=>purchase(item,false)}><ShoppingCart size={14}/> Add to cart</button><button type="button" disabled={!item.in_stock||action===item.id} onClick={()=>purchase(item,true)}><Zap size={14}/> Buy now</button>{item.tryon_available&&<button type="button" disabled={!item.in_stock} onClick={()=>{window.location.href='/try-on?product_id='+encodeURIComponent(item.id)+'&tenant='+encodeURIComponent(item.store.slug)}}><Sparkles size={14}/> Try On</button>}</div></div>
    </article></div>)}
    {!products.length&&<div className="col-12"><p className="text-muted mb-0">No products are currently available.</p></div>}
   </div>
   <div className="d-flex align-items-center justify-content-between mb-2"><h5 className="mb-0"><Briefcase size={17} className="me-2"/>Latest services</h5><small className="text-muted">{data.counts?.services||0} available</small></div>
   <div className="row g-3">
    {services.map(item=><div className="col-6 col-md-4 col-xl-3" key={item.id}><a href={'/services/'+encodeURIComponent(item.store.slug)} className="text-decoration-none text-reset h-100 d-block border rounded-3 overflow-hidden">
     <div style={{height:125,background:'#f3ecdf',display:'grid',placeItems:'center'}}>{item.image_url?<img src={productImageUrl(item.image_url)} alt={item.name} style={{width:'100%',height:'100%',objectFit:'contain'}}/>:<Briefcase size={28} className="text-muted"/>}</div>
     <div className="mm-dashboard-service-info"><b>{item.name}</b><strong>{item.price?money(item.price,item.currency):'Contact for price'}</strong></div>
    </a></div>)}
    {!services.length&&<div className="col-12"><p className="text-muted mb-0">No services are currently available.</p></div>}
   </div>
  </>}
 </section>;
}
