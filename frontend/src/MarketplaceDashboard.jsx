import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {productImageUrl} from './utils/productMedia';
import {ArrowRight,Briefcase,RefreshCw,ShoppingBag,Store} from 'lucide-react';

const money=(value,currency='INR')=>new Intl.NumberFormat('en-IN',{style:'currency',currency,maximumFractionDigits:0}).format(Number(value||0));

export default function MarketplaceDashboard(){
 const [data,setData]=useState({products:[],services:[],counts:{products:0,services:0}});
 const [loading,setLoading]=useState(true),[error,setError]=useState('');
 useEffect(()=>{
  let active=true;
  api.get('/marketplace/home-feed',{params:{listing_type:'all',page:1,page_size:8}})
   .then(({data})=>{if(active)setData(data)})
   .catch(error=>{if(active)setError(error.response?.data?.detail||'Unable to load marketplace listings.')})
   .finally(()=>{if(active)setLoading(false)});
  return()=>{active=false};
 },[]);
 const products=data.products||[],services=data.services||[];
 return <section className="panel-card mb-4 mm-dashboard-marketplace">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><span className="eyebrow">MENMOZHI MARKETPLACE</span><h4 className="mb-1">Discover products & services</h4><p className="text-muted mb-0">Explore products and services from participating retailers.</p></div>
   <a className="btn btn-outline-primary btn-sm" href="/shop">Explore marketplace <ArrowRight size={15}/></a>
  </div>
  {error&&<div className="alert alert-warning py-2">{error}</div>}
  {loading?<div className="text-muted py-3"><RefreshCw size={16} className="spin me-2"/>Loading marketplace listings…</div>:<>
   <div className="d-flex align-items-center justify-content-between mb-2"><h5 className="mb-0"><ShoppingBag size={17} className="me-2"/>Latest products</h5><small className="text-muted">{data.counts?.products||0} available</small></div>
   <div className="row g-3 mb-4">
    {products.map(item=><div className="col-6 col-md-4 col-xl-3" key={item.id}><a href={'/shop/'+encodeURIComponent(item.store.slug)+'?product_id='+encodeURIComponent(item.id)} className="text-decoration-none text-reset h-100 d-block border rounded-3 overflow-hidden">
     <div style={{height:150,background:'#f3ecdf',display:'grid',placeItems:'center'}}>{item.image_url?<img src={productImageUrl(item.image_url)} alt={item.name} style={{width:'100%',height:'100%',objectFit:'contain'}}/>:<Store size={30} className="text-muted"/>}</div>
     <div className="p-2"><b className="d-block text-truncate">{item.name}</b><small className="text-muted d-block text-truncate">{item.store.name}</small><strong>{money(item.price,item.currency)}</strong><small className={item.in_stock?"d-block text-success":"d-block text-danger"}>{item.in_stock?`Available in store · ${item.available_stock}`:"Not available in this retailer store"}</small></div>
    </a></div>)}
    {!products.length&&<div className="col-12"><p className="text-muted mb-0">No products are currently available.</p></div>}
   </div>
   <div className="d-flex align-items-center justify-content-between mb-2"><h5 className="mb-0"><Briefcase size={17} className="me-2"/>Latest services</h5><small className="text-muted">{data.counts?.services||0} available</small></div>
   <div className="row g-3">
    {services.map(item=><div className="col-6 col-md-4 col-xl-3" key={item.id}><a href={'/services/'+encodeURIComponent(item.store.slug)} className="text-decoration-none text-reset h-100 d-block border rounded-3 overflow-hidden">
     <div style={{height:125,background:'#f3ecdf',display:'grid',placeItems:'center'}}>{item.image_url?<img src={productImageUrl(item.image_url)} alt={item.name} style={{width:'100%',height:'100%',objectFit:'contain'}}/>:<Briefcase size={28} className="text-muted"/>}</div>
     <div className="p-2"><b className="d-block text-truncate">{item.name}</b><small className="text-muted d-block text-truncate">{item.store.name}</small><strong>{item.price?money(item.price,item.currency):'Contact for price'}</strong></div>
    </a></div>)}
    {!services.length&&<div className="col-12"><p className="text-muted mb-0">No services are currently available.</p></div>}
   </div>
  </>}
 </section>;
}
