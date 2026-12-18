import {useEffect,useMemo,useState} from 'react';
import {api} from './store/auth';
import {productImageUrl} from './utils/productMedia';
import {ArrowRight,Briefcase,RefreshCw,ShoppingBag,Store,ShoppingCart,Sparkles,Zap,Search,SlidersHorizontal,MapPin,ChevronLeft,ChevronRight} from 'lucide-react';

const money=(value,currency='INR')=>new Intl.NumberFormat('en-IN',{style:'currency',currency,maximumFractionDigits:0}).format(Number(value||0));

export default function MarketplaceDashboard(){
 const [products,setProducts]=useState([]),[services,setServices]=useState([]);
 const [counts,setCounts]=useState({products:0,services:0});
 const [categories,setCategories]=useState({products:[],services:[]});
 const [filters,setFilters]=useState({q:'',category:'',city:'',state:'',pincode:'',min_price:'',max_price:'',availability:'',discount_only:false,virtual_tryon:false});
 const [productPage,setProductPage]=useState(1),[servicePage,setServicePage]=useState(1),[pageSize,setPageSize]=useState(8);
 const [loading,setLoading]=useState(true),[action,setAction]=useState(''),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const [showFilters,setShowFilters]=useState(false);
 const [productPages,setProductPages]=useState(1),[servicePages,setServicePages]=useState(1);
 const [refreshKey,setRefreshKey]=useState(0);
 useEffect(()=>{
  let active=true;
  const timer=setTimeout(async()=>{
   setLoading(true);setError('');
   const common={q:filters.q||undefined,category:filters.category||undefined,city:filters.city||undefined,state:filters.state||undefined,pincode:filters.pincode||undefined,min_price:filters.min_price||undefined,max_price:filters.max_price||undefined,availability:filters.availability||undefined,discount_only:filters.discount_only||undefined,virtual_tryon:filters.virtual_tryon||undefined,page_size:pageSize};
   try{
    const [p,s]=await Promise.all([
     api.get('/marketplace/home-feed',{params:{...common,listing_type:'products',page:productPage}}),
     api.get('/marketplace/home-feed',{params:{...common,listing_type:'services',page:servicePage}})
    ]);
    if(!active)return;
    setProducts(p.data.products||[]);setServices(s.data.services||[]);
    setCounts({products:p.data.counts?.products||0,services:s.data.counts?.services||0});
    setCategories({products:p.data.categories?.products||[],services:s.data.categories?.services||[]});
    setProductPages(Math.max(1,p.data.pagination?.products_pages||1));
    setServicePages(Math.max(1,s.data.pagination?.services_pages||1));
   }catch(err){if(active)setError(err.response?.data?.detail||'Unable to load marketplace listings.')}
   finally{if(active)setLoading(false)}
  },250);
  return()=>{active=false;clearTimeout(timer)};
 },[filters,productPage,servicePage,pageSize,refreshKey]);
 const categoryOptions=useMemo(()=>[...new Set([...categories.products,...categories.services])].sort((a,b)=>a.localeCompare(b)),[categories]);
 function updateFilter(key,value){setFilters(old=>({...old,[key]:value}));setProductPage(1);setServicePage(1)}
 function clearFilters(){setFilters({q:'',category:'',city:'',state:'',pincode:'',min_price:'',max_price:'',availability:'',discount_only:false,virtual_tryon:false});setProductPage(1);setServicePage(1)}
 async function purchase(item,buyNow=false){
  if(action)return;setAction(item.id);setNotice('');
  try{
   await api.post('/commerce/cart/items',{product_id:item.id,quantity:1,tenant_slug:item.store.slug});
   if(buyNow){window.location.href='/checkout?tenant='+encodeURIComponent(item.store.slug)}
   else{setNotice(item.name+' added to cart.');window.setTimeout(()=>setNotice(''),2600)}
  }catch(err){setNotice(err.response?.data?.detail||'Unable to add this product to your cart.')}
  finally{setAction('')}
 }
 const pager=(label,page,pages,setPage)=> <div className="d-flex align-items-center justify-content-between gap-2 mt-3 mb-4 mm-marketplace-pager"><small className="text-muted">{label} · Page {page} of {pages}</small><div className="d-flex gap-2"><button type="button" className="btn btn-sm btn-outline-primary" disabled={page<=1||loading} onClick={()=>setPage(v=>Math.max(1,v-1))}><ChevronLeft size={15}/> Previous</button><button type="button" className="btn btn-sm btn-outline-primary" disabled={page>=pages||loading} onClick={()=>setPage(v=>Math.min(pages,v+1))}>Next <ChevronRight size={15}/></button></div></div>;
 return <section className="panel-card mb-4 mm-dashboard-marketplace">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><span className="eyebrow">MENMOZHI MARKETPLACE</span><h4 className="mb-1">Discover products & services</h4><p className="text-muted mb-0">Search and explore products and services from participating retailers.</p></div>
   <a className="btn btn-outline-primary btn-sm" href="/shop">Explore marketplace <ArrowRight size={15}/></a>
  </div>
  <div className="mm-marketplace-searchbar"><Search size={17}/><input value={filters.q} onChange={e=>updateFilter('q',e.target.value)} placeholder="Search products, services, brands or retailers" aria-label="Search products and services"/><button type="button" className="btn btn-outline-primary btn-sm" onClick={()=>setShowFilters(v=>!v)}><SlidersHorizontal size={15}/> Filters</button><button type="button" className="btn btn-light btn-sm" onClick={()=>setRefreshKey(v=>v+1)} title="Refresh"><RefreshCw size={15}/></button></div>
  {showFilters&&<div className="mm-marketplace-filters">
   <label>Category<select className="form-select form-select-sm" value={filters.category} onChange={e=>updateFilter('category',e.target.value)}><option value="">All categories</option>{categoryOptions.map(c=><option key={c} value={c}>{c}</option>)}</select></label>
   <label>City / Location<input className="form-control form-control-sm" value={filters.city} onChange={e=>updateFilter('city',e.target.value)} placeholder="City"/></label>
   <label>State<input className="form-control form-control-sm" value={filters.state} onChange={e=>updateFilter('state',e.target.value)} placeholder="State"/></label>
   <label>PIN code<input className="form-control form-control-sm" value={filters.pincode} onChange={e=>updateFilter('pincode',e.target.value)} placeholder="PIN code"/></label>
   <label>Min. price<input className="form-control form-control-sm" type="number" min="0" value={filters.min_price} onChange={e=>updateFilter('min_price',e.target.value)} placeholder="₹ Min"/></label>
   <label>Max. price<input className="form-control form-control-sm" type="number" min="0" value={filters.max_price} onChange={e=>updateFilter('max_price',e.target.value)} placeholder="₹ Max"/></label>
   <label>Availability<select className="form-select form-select-sm" value={filters.availability} onChange={e=>updateFilter('availability',e.target.value)}><option value="">Any availability</option><option value="in_stock">Available</option><option value="out_of_stock">Out of stock</option></select></label>
   <div className="d-flex flex-column justify-content-center gap-2"><label className="form-check"><input className="form-check-input" type="checkbox" checked={filters.discount_only} onChange={e=>updateFilter('discount_only',e.target.checked)}/> Offers only</label><label className="form-check"><input className="form-check-input" type="checkbox" checked={filters.virtual_tryon} onChange={e=>updateFilter('virtual_tryon',e.target.checked)}/> Virtual Try-On</label></div>
   <div className="d-flex align-items-end"><button type="button" className="btn btn-sm btn-outline-secondary" onClick={clearFilters}>Clear filters</button></div>
  </div>}
  {error&&<div className="alert alert-warning py-2">{error}</div>}
  {notice&&<div className="mm-cart-added-toast" role="status" aria-live="polite"><ShoppingCart size={17}/><span>{notice}</span></div>}
  {loading?<div className="text-muted py-3"><RefreshCw size={16} className="spin me-2"/>Loading marketplace listings…</div>:<>
   <div className="d-flex align-items-center justify-content-between mb-2"><h5 className="mb-0"><ShoppingBag size={17} className="me-2"/>Products</h5><small className="text-muted">{counts.products} available</small></div>
   <div className="row g-3 mb-2">
    {products.map(item=><div className="col-6 col-md-4 col-xl-3" key={item.id}><article className="h-100 d-flex flex-column border rounded-4 overflow-hidden shadow-sm mm-retailer-product-tile">
     <a href={'/shop/'+encodeURIComponent(item.store.slug)+'?product_id='+encodeURIComponent(item.id)} className="mm-dashboard-product-image">{item.image_url?<img src={productImageUrl(item.image_url)} alt={item.name} loading="lazy" style={{width:'100%',height:'100%',objectFit:'contain',objectPosition:'center'}}/>:<Store size={30} className="text-muted"/>}</a>
     <div className="mm-dashboard-product-info"><b className="mm-dashboard-product-name">{item.name}</b><small className="text-muted">{item.store.name} · {item.category}</small><strong className="mm-dashboard-product-price">{money(item.price,item.currency)}</strong><small className={item.in_stock?"mm-dashboard-stock-ok":"mm-dashboard-stock-no"}>{item.in_stock?`Available · ${item.available_stock} in stock`:"Currently unavailable"}</small><a className="mm-dashboard-card-cta" href={'/shop/'+encodeURIComponent(item.store.slug)+'?product_id='+encodeURIComponent(item.id)}>View details <ArrowRight size={14}/></a><div className="mm-dashboard-purchase-actions"><button type="button" disabled={!item.in_stock||action===item.id} onClick={()=>purchase(item,false)}><ShoppingCart size={14}/> Add to cart</button><button type="button" disabled={!item.in_stock||action===item.id} onClick={()=>purchase(item,true)}><Zap size={14}/> Buy now</button>{item.tryon_available&&<button type="button" disabled={!item.in_stock} onClick={()=>{window.location.href='/try-on?product_id='+encodeURIComponent(item.id)+'&tenant='+encodeURIComponent(item.store.slug)}}><Sparkles size={14}/> Try On</button>}</div></div>
    </article></div>)}
    {!products.length&&<div className="col-12"><p className="text-muted mb-0">No products match these search filters.</p></div>}
   </div>
   {pager('Products',productPage,productPages,setProductPage)}
   <div className="d-flex align-items-center justify-content-between mb-2"><h5 className="mb-0"><Briefcase size={17} className="me-2"/>Services</h5><small className="text-muted">{counts.services} available</small></div>
   <div className="row g-3 mb-2">
    {services.map(item=><div className="col-6 col-md-4 col-xl-3" key={item.id}><a href={'/services/'+encodeURIComponent(item.store.slug)+'/'+encodeURIComponent(item.slug||item.id)} className="text-decoration-none text-reset h-100 d-block border rounded-3 overflow-hidden">
     <div style={{height:125,background:'#f3ecdf',display:'grid',placeItems:'center'}}>{item.image_url?<img src={productImageUrl(item.image_url)} alt={item.name} loading="lazy" style={{width:'100%',height:'100%',objectFit:'contain'}}/>:<Briefcase size={28} className="text-muted"/>}</div>
     <div className="mm-dashboard-service-info"><b>{item.name}</b><small className="d-block text-muted">{item.store.name} · {item.category}</small><strong>{item.price?money(item.price,item.currency):'Contact for price'}</strong></div>
    </a></div>)}
    {!services.length&&<div className="col-12"><p className="text-muted mb-0">No services match these search filters.</p></div>}
   </div>
   {pager('Services',servicePage,servicePages,setServicePage)}
   <div className="d-flex align-items-center gap-2 mt-2"><label className="small text-muted" htmlFor="mm-marketplace-page-size">Items per page</label><select id="mm-marketplace-page-size" className="form-select form-select-sm" style={{width:90}} value={pageSize} onChange={e=>{setPageSize(Number(e.target.value));setProductPage(1);setServicePage(1)}}><option value="8">8</option><option value="12">12</option><option value="24">24</option><option value="48">48</option></select></div>
  </>}
 </section>;
}
