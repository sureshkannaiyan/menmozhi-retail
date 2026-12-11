import {useEffect,useState} from 'react';
import {Store,ArrowRight,RefreshCw} from 'lucide-react';
import {api} from './store/auth';
import {productImageUrl} from './utils/productMedia';
import './storefront.css';

export default function TenantDirectory(){
 const [stores,setStores]=useState([]);
 const [loading,setLoading]=useState(true);
 const [error,setError]=useState('');
 useEffect(()=>{
  let active=true;
  async function load(){
   try{
    // When this page is opened through a retailer's custom domain, the host
    // resolves directly to that tenant. Shared marketplace hosts instead
    // receive a 400 here and continue to the public directory.
    const config=await api.get('/storefront/config');
    const slug=config.data?.tenant?.slug;
    if(active&&slug){
     window.location.replace('/shop/'+encodeURIComponent(slug));
     return;
    }
   }catch{
    // No custom-domain tenant on this host; show the shared directory below.
   }
   try{
    const {data}=await api.get('/storefront/tenants');
    if(active)setStores(Array.isArray(data.items)?data.items:[]);
   }catch(err){
    if(active)setError(err.response?.data?.detail||'Unable to load retailer stores.');
   }finally{
    if(active)setLoading(false);
   }
  }
  load();
  return()=>{active=false};
 },[]);
 return <main className="tenant-directory">
  <header className="tenant-directory-header">
   <div className="tenant-directory-brand"><span className="tenant-directory-mark">M</span><span><b>MENMOZHI</b><small>RETAIL MARKETPLACE</small></span></div>
   <span className="tenant-directory-caption">Independent retailer stores</span>
  </header>
  <section className="tenant-directory-intro">
   <span className="tenant-directory-kicker">DISCOVER RETAILERS</span>
   <h1>Shop from your favourite stores</h1>
   <p>Browse products, check availability and place orders directly with each retailer.</p>
  </section>
  {error&&<div className="tenant-directory-alert" role="alert">{error}<button type="button" onClick={()=>{setLoading(true);setError('');api.get('/storefront/tenants').then(({data})=>setStores(data.items||[])).catch(e=>setError(e.response?.data?.detail||'Unable to load retailer stores.')).finally(()=>setLoading(false))}}>Retry</button></div>}
  {loading?<div className="tenant-directory-empty"><RefreshCw className="spin" size={22}/> Loading stores…</div>
   :stores.length?<section className="tenant-directory-grid" aria-label="Retailer stores">
    {stores.map(store=><a key={store.id} className="tenant-directory-card" href={'/shop/'+encodeURIComponent(store.slug)} style={{'--store-primary':store.primary_color||'#2456a6'}}>
      <div className="tenant-directory-logo">{store.logo_url?<img src={productImageUrl(store.logo_url)} alt={store.name+' logo'}/>:<Store size={25}/>}</div>
      <div className="tenant-directory-card-copy"><h2>{store.name}</h2><small>Visit store</small></div>
      <span className="tenant-directory-arrow"><ArrowRight size={19}/></span>
    </a>)}
   </section>:<div className="tenant-directory-empty"><Store size={30}/><b>No retailer stores are available yet</b><span>Retailer storefronts will appear here after they are activated.</span></div>}
  <footer className="tenant-directory-footer">Powered by Menmozhi Technologies</footer>
 </main>;
}
