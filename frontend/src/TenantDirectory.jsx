import {useEffect,useState} from 'react';
import {Store,ArrowRight,RefreshCw,Search,MapPin,Sparkles,ShoppingBag,Briefcase,Star,Lock,SlidersHorizontal} from 'lucide-react';
import {api,useAuth} from './store/auth';
import {productImageUrl} from './utils/productMedia';
import './storefront.css';
import './marketplace-pagination.css';

const image=productImageUrl;
const empty={q:'',listing_type:'all',category:'',brand:'',village:'',city:'',state:'',country:'',pincode:''};
const money=(v,c='INR')=>new Intl.NumberFormat('en-IN',{style:'currency',currency:c,maximumFractionDigits:0}).format(Number(v||0));

export default function TenantDirectory(){
 const token=useAuth(s=>s.token);
 const [data,setData]=useState({stores:[],featured_stores:[],products:[],services:[],categories:{products:[],services:[]},locations:[]});
 const [filters,setFilters]=useState(empty),[loading,setLoading]=useState(true),[error,setError]=useState(''),[page,setPage]=useState(1);
 useEffect(()=>{let active=true;api.get('/storefront/config').then(({data})=>{const slug=data?.tenant?.slug;if(active&&slug)window.location.replace('/shop/'+encodeURIComponent(slug))}).catch(()=>{});return()=>{active=false}},[]);
 useEffect(()=>{
  let active=true;
  api.get('/marketplace/home-feed',{params:{...filters,page,page_size:24}}).then(({data})=>{if(active)setData(previous=>page===1?({...data}):({...data,products:[...(previous.products||[]),...(data.products||[])],services:[...(previous.services||[]),...(data.services||[])]}))})
   .catch(e=>{if(active)setError(e.response?.data?.detail||'Unable to load marketplace listings.')})
   .finally(()=>{if(active)setLoading(false)});
  return()=>{active=false};
 },[filters,page]);
 const locations=data.locations||[];
 const options=(key)=>[...new Set(locations.map(x=>x[key]).filter(Boolean))].sort();
 const categories=filters.listing_type==='services'?(data.categories?.services||[]):(data.categories?.products||[]);
 const visibleProducts=filters.listing_type==='services'?[]:(data.products||[]);
 const visibleServices=filters.listing_type==='products'?[]:(data.services||[]);
 const hasFilters=Object.entries(filters).some(([k,v])=>v&&k!=='listing_type');
 function change(key,value){setPage(1);setFilters(v=>({...v,[key]:value}))}
 function requireLogin(path){if(token){window.location.href=path;return}sessionStorage.setItem('menmozhi_marketplace_next',path);window.location.href='/login'}
 return <main className="marketplace-home">
  <header className="marketplace-nav">
   <a className="marketplace-brand" href="/"><span className="marketplace-mark">M</span><span><b>MENMOZHI</b><small>MARKETPLACE</small></span></a>
   <div className="marketplace-nav-links"><a href="#discover">Explore</a><a href="#stores">Stores</a><a href="#services">Services</a>{token?<a href="/dashboard">My account</a>:<a className="marketplace-login" href="/login">Sign in</a>}</div>
  </header>
  <section className="marketplace-hero">
   <div className="marketplace-hero-copy"><span className="marketplace-eyebrow">DISCOVER LOCAL · SHOP GLOBAL</span>
    <h1>Find what you love.<br/><em>From stores near you.</em></h1>
    <p>Discover trusted retailers, unique products and services from local businesses across India.</p>
    <div className="marketplace-search"><Search size={19}/><input value={filters.q} onChange={e=>change('q',e.target.value)} placeholder="Describe what you are looking for…" aria-label="Search products and services"/><button onClick={()=>document.getElementById('discover')?.scrollIntoView({behavior:'smooth'})}>Search <ArrowRight size={16}/></button></div>
    <div className="marketplace-hero-meta"><span><Store size={15}/> Independent stores</span><span><MapPin size={15}/> Local discovery</span><span><Sparkles size={15}/> Virtual try-on</span></div>
   </div>
   <div className="marketplace-hero-art" aria-hidden="true"><div className="marketplace-orb marketplace-orb-one"/><div className="marketplace-orb marketplace-orb-two"/><div className="marketplace-art-card"><Sparkles size={22}/><b>Try it on</b><small>Before you buy</small></div></div>
  </section>
  <section className="marketplace-vto-banner"><div className="marketplace-vto-icon"><Sparkles size={23}/></div><div><b>See how it looks on you with AI Virtual Try-On</b><span>Explore eligible jewellery, fashion and lifestyle products with a virtual preview.</span></div><span className="marketplace-vto-pill">AVAILABLE ON SELECT PRODUCTS</span></section>
  <section className="marketplace-featured" id="stores"><div className="marketplace-section-heading"><div><span>HANDPICKED FOR YOU</span><h2>Featured stores</h2><p>Retailers selected by our marketplace team.</p></div><a href="#discover">Explore marketplace <ArrowRight size={16}/></a></div>
   {(data.featured_stores||[]).length?<div className="marketplace-store-grid">{data.featured_stores.map(store=><a className="marketplace-store-card" key={store.id} href={'/shop/'+encodeURIComponent(store.slug)} style={{'--store-primary':store.primary_color||'#2456a6'}}><div className="marketplace-store-cover">{store.cover_url&&<img src={image(store.cover_url)} alt=""/>}<span><Star size={13} fill="currentColor"/> FEATURED</span></div><div className="marketplace-store-info">{store.logo_url?<img src={image(store.logo_url)} alt=""/>:<i>{(store.name||'M')[0]}</i>}<div><b>{store.name}</b><small>{[store.location?.city,store.location?.state].filter(Boolean).join(', ')||'India'}</small></div><ArrowRight size={17}/></div></a>)}</div>:<div className="marketplace-empty-featured">Featured retailers will appear here when selected by the Super Admin.</div>}
  </section>
  <section className="marketplace-discovery" id="discover">
   <div className="marketplace-section-heading"><div><span>THE MARKETPLACE</span><h2>Explore products & services</h2><p>Browse public previews. Sign in to see full details and connect with sellers.</p></div></div>
   <div className="marketplace-type-tabs"><button className={filters.listing_type==='all'?'active':''} onClick={()=>change('listing_type','all')}>All listings</button><button className={filters.listing_type==='products'?'active':''} onClick={()=>change('listing_type','products')}><ShoppingBag size={15}/> Products</button><button className={filters.listing_type==='services'?'active':''} onClick={()=>change('listing_type','services')}><Briefcase size={15}/> Services</button></div>
   <div className="marketplace-filter-panel"><div className="marketplace-filter-title"><SlidersHorizontal size={16}/> Refine your search</div><div className="marketplace-filter-grid">
    <label>Category<select value={filters.category} onChange={e=>change('category',e.target.value)}><option value="">All categories</option>{categories.map(x=><option key={x}>{x}</option>)}</select></label>
    <label>Brand<input value={filters.brand} onChange={e=>change('brand',e.target.value)} placeholder="Any brand"/></label>
    {['village','city','state','country','pincode'].map(key=><label key={key}>{key==='pincode'?'PIN code':key[0].toUpperCase()+key.slice(1)}<select value={filters[key]} onChange={e=>change(key,e.target.value)}><option value="">All</option>{options(key).map(x=><option key={x}>{x}</option>)}</select></label>)}
   </div>{hasFilters&&<button className="marketplace-clear" onClick={()=>setFilters(v=>({...empty,listing_type:v.listing_type}))}>Clear filters</button>}</div>
   {error&&<div className="marketplace-error">{error}<button onClick={()=>{setError('');setLoading(true);setFilters(v=>({...v}))}}>Retry</button></div>}
   {loading?<div className="marketplace-loading"><RefreshCw className="spin"/> Loading marketplace…</div>:<>
    {(filters.listing_type!=='services')&&<div className="marketplace-listing-section"><div className="marketplace-listing-heading"><div><span>JUST LISTED</span><h3>Latest products</h3></div><small>{data.counts?.products??visibleProducts.length} listings</small></div>
     <div className="marketplace-product-grid">{visibleProducts.map(p=><article className="marketplace-product-card" key={p.id}><div className="marketplace-product-image">{p.image_url?<img src={image(p.image_url)} alt={p.name}/>:<div className="marketplace-product-placeholder"><ShoppingBag size={30}/></div>}{p.tryon_available&&<span className="marketplace-tryon-tag"><Sparkles size={12}/> Virtual Try-On</span>}</div><div className="marketplace-product-copy"><small>{p.brand||p.category}</small><b>{p.name}</b><span>{p.store.name}</span><strong>{money(p.price,p.currency)}</strong><button onClick={()=>requireLogin('/shop/'+encodeURIComponent(p.store.slug)+'?product_id='+encodeURIComponent(p.id))}><Lock size={13}/> Login to view details</button></div></article>)}</div>
     {!visibleProducts.length&&<div className="marketplace-no-results">No products match these filters.</div>}
    </div>}
    {(filters.listing_type!=='products')&&<div className="marketplace-listing-section" id="services"><div className="marketplace-listing-heading"><div><span>JUST LISTED</span><h3>Latest services</h3></div><small>{data.counts?.services??visibleServices.length} listings</small></div>
     <div className="marketplace-service-grid">{visibleServices.map(p=><article className="marketplace-service-card" key={p.id}><div className="marketplace-service-image">{p.image_url?<img src={image(p.image_url)} alt={p.name}/>:<div><Briefcase size={28}/></div>}</div><div><small>{p.category}</small><b>{p.name}</b><span>{p.store.name} · {[p.location?.city,p.location?.state].filter(Boolean).join(', ')}</span><strong>{p.price?money(p.price,p.currency):'Request a quote'}</strong><button onClick={()=>requireLogin('/services/'+encodeURIComponent(p.store.slug))}><Lock size={13}/> Login to view details</button></div></article>)}</div>
     {!visibleServices.length&&<div className="marketplace-no-results">No services match these filters.</div>}
    </div>}
    {((filters.listing_type==='all'&&(data.pagination?.products_has_more||data.pagination?.services_has_more))||(filters.listing_type==='products'&&data.pagination?.products_has_more)||(filters.listing_type==='services'&&data.pagination?.services_has_more))&&<div className="marketplace-load-more-wrap"><button className="marketplace-load-more" disabled={loading} onClick={()=>setPage(v=>v+1)}>{loading?'Loading…':'Load more listings'} <ArrowRight size={16}/></button><small>Showing page {page} of {Math.max(data.pagination?.products_pages||0,data.pagination?.services_pages||0)}</small></div>}
   </>}
  </section>
  <footer className="marketplace-footer"><div className="marketplace-brand"><span className="marketplace-mark">M</span><span><b>MENMOZHI</b><small>MARKETPLACE</small></span></div><span>Discover local businesses. Shop with confidence.</span><small>Powered by Menmozhi Technologies</small></footer>
 </main>;
}
