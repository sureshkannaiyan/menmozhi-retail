import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {productImageUrl} from './utils/productMedia';
import {ArrowRight,Briefcase,RefreshCw,ShoppingBag,Store,ShoppingCart,Sparkles,Zap,Filter,Search} from 'lucide-react';

const money=(value,currency='INR')=>new Intl.NumberFormat('en-IN',{style:'currency',currency,maximumFractionDigits:0}).format(Number(value||0));

export default function MarketplaceDashboard(){
 const [data,setData]=useState({products:[],services:[],counts:{products:0,services:0},categories:{products:[],services:[]},locations:[],pagination:{}});
 const [loading,setLoading]=useState(true),[error,setError]=useState(''),[action,setAction]=useState(''),[notice,setNotice]=useState('');
 const [query,setQuery]=useState(''),[searchText,setSearchText]=useState(''),[type,setType]=useState('all'),[category,setCategory]=useState(''),[city,setCity]=useState(''),[availability,setAvailability]=useState(''),[minPrice,setMinPrice]=useState(''),[maxPrice,setMaxPrice]=useState(''),[page,setPage]=useState(1),[pageSize,setPageSize]=useState(24);
 useEffect(()=>{if(!notice)return;const t=setTimeout(()=>setNotice(''),2000);return()=>clearTimeout(t)},[notice]);
 useEffect(()=>{
  let active=true;setLoading(true);setError('');
  const params={listing_type:type,page,page_size:pageSize,q:query.trim()||undefined,category:category||undefined,city:city||undefined,availability:availability||undefined,min_price:minPrice||undefined,max_price:maxPrice||undefined};
  api.get('/marketplace/home-feed',{params})
   .then(({data})=>{if(active)setData(data)})
   .catch(error=>{if(active)setError(error.response?.data?.detail||'Unable to load marketplace listings.')})
   .finally(()=>{if(active)setLoading(false)});
  return()=>{active=false};
 },[query,type,category,city,availability,minPrice,maxPrice,page,pageSize]);
 function changeFilter(setter,value){setter(value);setPage(1)}
 const products=data.products||[],services=data.services||[];
 const locations=data.locations||[];
 const categories=type==='services'?(data.categories?.services||[]):(data.categories?.products||[]);
 const hasMore=type==='products'?!!data.pagination?.products_has_more:type==='services'?!!data.pagination?.services_has_more:!!(data.pagination?.products_has_more||data.pagination?.services_has_more);
 async function purchase(item,buyNow=false){
  if(action)return;setAction(item.id);setNotice('');
  try{await api.post('/commerce/cart/items',{product_id:item.id,quantity:1,tenant_slug:item.store.slug});window.dispatchEvent(new Event('menmozhi:commerce-updated'));
   if(buyNow){window.location.assign('/checkout?tenant='+encodeURIComponent(item.store.slug));return}
   setNotice(item.name+' added to cart.');
  }catch(error){setNotice(error.response?.data?.detail||'Unable to add this product to your cart.')}
  finally{setAction('')}
 }
 return <section className="panel-card mb-4 mm-dashboard-marketplace">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><span className="eyebrow">MENMOZHI MARKETPLACE</span><h4 className="mb-1">Discover products & services</h4><p className="text-muted mb-0">Search, filter and explore listings from participating retailers and service providers.</p></div>
   <a className="btn btn-outline-primary btn-sm" href="/shop">Explore marketplace <ArrowRight size={15}/></a>
  </div>
  <div className="row g-2 align-items-end mb-3 mm-customer-marketplace-filters">
   <div className="col-12 col-md-4"><label className="form-label small fw-semibold">Search</label><div className="input-group"><input className="form-control" value={searchText} onChange={e=>setSearchText(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();changeFilter(setQuery,searchText)}}} placeholder="Search by name, need, style, brand or service"/><button className="btn btn-primary" type="button" aria-label="Search marketplace" title="Search" onClick={()=>changeFilter(setQuery,searchText)}><Search size={17}/></button></div></div>
   <div className="col-6 col-md-2"><label className="form-label small fw-semibold">Listing type</label><select className="form-select" value={type} onChange={e=>changeFilter(setType,e.target.value)}><option value="all">All listings</option><option value="products">Products</option><option value="services">Services</option></select></div>
   <div className="col-6 col-md-2"><label className="form-label small fw-semibold">Category</label><select className="form-select" value={category} onChange={e=>changeFilter(setCategory,e.target.value)}><option value="">All categories</option>{categories.map(x=><option key={x} value={x}>{x}</option>)}</select></div>
   <div className="col-6 col-md-2"><label className="form-label small fw-semibold">City</label><select className="form-select" value={city} onChange={e=>changeFilter(setCity,e.target.value)}><option value="">All cities</option>{[...new Set(locations.map(x=>x.city).filter(Boolean))].sort().map(x=><option key={x} value={x}>{x}</option>)}</select></div>
   <div className="col-6 col-md-2"><label className="form-label small fw-semibold">Availability</label><select className="form-select" value={availability} onChange={e=>changeFilter(setAvailability,e.target.value)}><option value="">Any</option><option value="in_stock">In stock</option><option value="out_of_stock">Out of stock</option></select></div><div className="col-6 col-md-2"><label className="form-label small fw-semibold">Minimum price (₹)</label><input type="number" min="0" className="form-control" value={minPrice} onChange={e=>changeFilter(setMinPrice,e.target.value)} placeholder="No minimum"/></div><div className="col-6 col-md-2"><label className="form-label small fw-semibold">Maximum price (₹)</label><input type="number" min="0" className="form-control" value={maxPrice} onChange={e=>changeFilter(setMaxPrice,e.target.value)} placeholder="No maximum"/></div>
  </div>
  {error&&<div className="alert alert-warning py-2">{error}</div>}
  {notice&&<div className="mm-cart-added-toast" role="status" aria-live="polite"><ShoppingCart size={17}/><span>{notice}</span></div>}
  {loading?<div className="text-muted py-3"><RefreshCw size={16} className="spin me-2"/>Loading marketplace listings…</div>:<>
   {type!=='services'&&<><div className="d-flex align-items-center justify-content-between mb-2"><h5 className="mb-0"><ShoppingBag size={17} className="me-2"/>Products</h5><small className="text-muted">{data.counts?.products||0} available</small></div><div className="row g-3 mb-4">
    {products.map(item=><div className="col-6 col-md-4 col-xl-3" key={item.id}><article className="h-100 d-flex flex-column border rounded-4 overflow-hidden shadow-sm mm-retailer-product-tile">
     <a href={'/shop/'+encodeURIComponent(item.store.slug)+'?product_id='+encodeURIComponent(item.id)} className="mm-dashboard-product-image">{item.image_url?<img src={productImageUrl(item.image_url)} alt={item.name} style={{width:'100%',height:'100%',objectFit:'contain',objectPosition:'center'}}/>:<Store size={30} className="text-muted"/>}</a>
     <div className="mm-dashboard-product-info"><b className="mm-dashboard-product-name">{item.name}</b><strong className="mm-dashboard-product-price">{money(item.price,item.currency)}</strong><small className={item.in_stock?"mm-dashboard-stock-ok":"mm-dashboard-stock-no"}>{item.in_stock?`Available · ${item.available_stock} in stock`:"Currently unavailable"}</small><a className="mm-dashboard-card-cta" href={'/shop/'+encodeURIComponent(item.store.slug)+'?product_id='+encodeURIComponent(item.id)}>View details <ArrowRight size={14}/></a><div className="mm-dashboard-purchase-actions"><button type="button" disabled={!item.in_stock||action===item.id} onClick={()=>purchase(item,false)}><ShoppingCart size={14}/> Add to cart</button><button type="button" disabled={!item.in_stock||action===item.id} onClick={()=>purchase(item,true)}><Zap size={14}/> Buy now</button>{item.tryon_available&&<button type="button" disabled={!item.in_stock} onClick={()=>{window.location.href='/try-on?product_id='+encodeURIComponent(item.id)+'&tenant='+encodeURIComponent(item.store.slug)}}><Sparkles size={14}/> Try On</button>}</div></div>
    </article></div>)}
    {!products.length&&<div className="col-12"><p className="text-muted mb-0">No products match these filters.</p></div>}
   </div></>}
   {type!=='products'&&<><div className="d-flex align-items-center justify-content-between mb-2"><h5 className="mb-0"><Briefcase size={17} className="me-2"/>Services</h5><small className="text-muted">{data.counts?.services||0} available</small></div><div className="row g-3 mb-3">
    {services.map(item=><div className="col-6 col-md-4 col-xl-3" key={item.id}><a href={'/services/'+encodeURIComponent(item.store.slug)+'/'+encodeURIComponent(item.slug||item.id)} className="text-decoration-none text-reset h-100 d-block border rounded-3 overflow-hidden"><div style={{height:125,background:'#f3ecdf',display:'grid',placeItems:'center'}}>{item.image_url?<img src={productImageUrl(item.image_url)} alt={item.name} style={{width:'100%',height:'100%',objectFit:'contain'}}/>:<Briefcase size={28} className="text-muted"/>}</div><div className="mm-dashboard-service-info"><b>{item.name}</b><strong>{item.price?money(item.price,item.currency):'Contact for price'}</strong></div></a></div>)}
    {!services.length&&<div className="col-12"><p className="text-muted mb-0">No services match these filters.</p></div>}
   </div></>}
   <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 border-top pt-3">
    <label className="small text-muted d-flex align-items-center gap-2">Show <select className="form-select form-select-sm" style={{width:78}} value={pageSize} onChange={e=>{setPage(1);setPageSize(Number(e.target.value))}}><option value={8}>8</option><option value={16}>16</option><option value={24}>24</option></select> per page</label>
    <div className="d-flex align-items-center gap-2"><span className="small text-muted">Page {page}</span><button className="btn btn-sm btn-outline-primary" disabled={page<=1||loading} onClick={()=>setPage(p=>Math.max(1,p-1))}>Previous</button><button className="btn btn-sm btn-primary" disabled={!hasMore||loading} onClick={()=>setPage(p=>p+1)}>Next page <ArrowRight size={14}/></button></div>
   </div>
  </>}
 </section>;
}
