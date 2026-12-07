import React from 'react';
import {useEffect,useMemo,useRef,useState} from 'react';
import {api,useAuth} from './store/auth';
import {ArrowLeft,Camera,Check,ChevronLeft,ChevronRight,Home,Info,MonitorPlay,RefreshCw,RotateCcw,ShoppingBag,Tag,X,LogIn,Settings,Image as ImageIcon,Sparkles} from 'lucide-react';
import './storefront.css';

const money=(v,c='INR')=>new Intl.NumberFormat('en-IN',{style:'currency',currency:c,maximumFractionDigits:0}).format(Number(v||0));
const photo=url=>url?(url.startsWith('http')?url:`${window.location.origin}${url}`):'';

export default function KioskExperience(){
 const token=useAuth(s=>s.token);
 const video=useRef(null);
 const [config,setConfig]=useState({});
 const [products,setProducts]=useState([]);
 const [selected,setSelected]=useState(null);
 const [selectedVariant,setSelectedVariant]=useState(null);
 const [stream,setStream]=useState(null);
 const [cameraError,setCameraError]=useState('');
 const [cameraBusy,setCameraBusy]=useState(false);
 const [devices,setDevices]=useState([]);
 const [deviceId,setDeviceId]=useState('');
 const [detailsOpen,setDetailsOpen]=useState(false);
 const [settingsOpen,setSettingsOpen]=useState(false);
 const [notice,setNotice]=useState('');
 const [physicalImage,setPhysicalImage]=useState(null);
 const [source,setSource]=useState('catalogue');
 const [kioskOutputMode,setKioskOutputMode]=useState('single');
 const [cartCount,setCartCount]=useState(()=>JSON.parse(localStorage.getItem('menmozhi_shop_cart')||'[]').reduce((n,x)=>n+Number(x.quantity||0),0));
 const [loading,setLoading]=useState(true);

 useEffect(()=>{
  Promise.all([api.get('/storefront/config'),api.get('/storefront/products',{params:{page:1,page_size:100,sort:'newest'}})])
   .then(([c,p])=>{setConfig(c.data||{});setProducts(p.data.items||[]);setSelected(p.data.items?.[0]||null);setSelectedVariant(p.data.items?.[0]?.variants?.find(v=>v.in_stock!==false)||p.data.items?.[0]?.variants?.[0]||null)})
   .catch(()=>setNotice('Unable to load the catalogue. Please refresh the kiosk.'))
   .finally(()=>setLoading(false));
 },[]);
 useEffect(()=>{if(video.current&&stream){video.current.srcObject=stream;video.current.play?.().catch(()=>{})}},[stream]);
 useEffect(()=>()=>stream?.getTracks().forEach(t=>t.stop()),[stream]);
 useEffect(()=>{
  if(stream){
   navigator.mediaDevices?.enumerateDevices?.().then(list=>setDevices(list.filter(d=>d.kind==='videoinput'))).catch(()=>{});
  }
 },[stream]);

 const business=config.business||{},branding=config.branding||{},currency=config.currency||'INR';
 const image=photo(selectedVariant?.image_url||selected?.images?.find(x=>x.is_primary)?.image_url||selected?.images?.[0]?.image_url);
 const hasVariants=!!selected?.variants?.length;
 const available=selected?.in_stock!==false&&(selectedVariant?.in_stock!==false);
 const needsVariant=hasVariants&&!selectedVariant;
 const cart=useMemo(()=>{try{return JSON.parse(localStorage.getItem('menmozhi_shop_cart')||'[]')}catch{return []}},[]);

 async function startCamera(nextDevice=deviceId){
  setCameraError('');setCameraBusy(true);
  try{
   if(!navigator.mediaDevices?.getUserMedia)throw new Error('This device does not provide camera access. Use HTTPS and a supported browser.');
   stream?.getTracks().forEach(t=>t.stop());
   const constraints={audio:false,video:nextDevice?{deviceId:{exact:nextDevice},width:{ideal:1920},height:{ideal:1080}}:{facingMode:{ideal:'user'},width:{ideal:1920},height:{ideal:1080}}};
   const next=await navigator.mediaDevices.getUserMedia(constraints);
   setStream(next);
   const track=next.getVideoTracks()[0];
   const actual=track?.getSettings?.().deviceId||nextDevice;
   if(actual)setDeviceId(actual);
   setCameraError('');
  }catch(e){setCameraError(e.message||'Unable to open the camera. Check camera permission and try again.')}
  finally{setCameraBusy(false)}
 }
 function stopCamera(){stream?.getTracks().forEach(t=>t.stop());setStream(null)}
 function switchCamera(){
  const idx=devices.findIndex(d=>d.deviceId===deviceId);
  const next=devices[(idx+1+devices.length)%devices.length];
  if(next)startCamera(next.deviceId);
  else startCamera('');
 }
 function addToCart(product=selected,quantity=1){
  const variant=product?.id===selected?.id?selectedVariant:null;
  if(!product||product.in_stock===false){setNotice('This product is currently out of stock.');return}
  if(product.variants?.length&&!variant){setNotice('Please choose a product option before adding it to cart.');setDetailsOpen(true);return}
  if(variant?.in_stock===false){setNotice('This product option is out of stock.');return}
  const key=`${product.id}:${variant?.id||'base'}`;
  const line={key,id:product.id,variant_id:variant?.id||null,variant_name:variant?.name||'',name:product.name,sku:variant?.sku||product.sku,price:variant?.selling_price||product.selling_price,image:variant?.image_url||product.images?.[0]?.image_url||'',quantity};
  const old=(()=>{try{return JSON.parse(localStorage.getItem('menmozhi_shop_cart')||'[]')}catch{return []}})();
  const found=old.find(x=>x.key===key);
  const next=found?old.map(x=>x.key===key?{...x,quantity:Number(x.quantity||0)+quantity}:x):[...old,line];
  localStorage.setItem('menmozhi_shop_cart',JSON.stringify(next));
  setCartCount(next.reduce((n,x)=>n+Number(x.quantity||0),0));
  if(token)api.post('/commerce/cart/items',{product_id:product.id,variant_id:variant?.id||null,quantity}).catch(()=>setNotice('Added locally; sign in again to sync your cart.'));
  setNotice(`${product.name} added to cart`);
 }
 function buyNow(){
  if(!selected||!available)return;
  if(needsVariant){setDetailsOpen(true);setNotice('Choose a product option before buying.');return}
  addToCart(selected,1);
  window.setTimeout(()=>{window.location.href='/checkout'},80);
 }
 function captureKioskPerson(){
  const node=video.current;
  if(!stream||!node||!node.videoWidth||!node.videoHeight)return false;
  const scale=Math.min(1,1440/node.videoWidth);
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(node.videoWidth*scale));
  canvas.height=Math.max(1,Math.round(node.videoHeight*scale));
  const context=canvas.getContext('2d');
  if(!context)throw new Error('Unable to prepare the live camera frame. Please try again.');
  context.drawImage(node,0,0,canvas.width,canvas.height);
  const data=canvas.toDataURL('image/jpeg',.82);
  if(data.length>3_500_000)throw new Error('The captured image is too large. Move closer to the camera and try again.');
  sessionStorage.setItem('menmozhi_kiosk_person_front',JSON.stringify({name:'kiosk-customer-front.jpg',data}));
  return true;
 }
 async function startTryOn(){
  try{
   if(stream&&video.current?.videoWidth)captureKioskPerson();
  }catch(e){setNotice(e.message||'Unable to capture the customer photo.');return}
  if(source==='catalogue'){
   if(!selected)return;
   if(!selected.vto_eligible){setNotice('This catalogue item is not enabled for Virtual Try-On.');return}
   window.location.href=`/try-on?product_id=${encodeURIComponent(selected.id)}&mode=kiosk&view_mode=${kioskOutputMode==='four'?'four':'single'}`;
   return;
  }
  if(!physicalImage){window.location.href=`/try-on?source=physical&mode=kiosk&view_mode=${kioskOutputMode==='four'?'four':'single'}`;return}
  try{
   const dataUrl=await new Promise((resolve,reject)=>{
    const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(new Error('Unable to prepare the physical product image.'));reader.readAsDataURL(physicalImage);
   });
   const img=new Image();
   await new Promise((resolve,reject)=>{img.onload=resolve;img.onerror=reject;img.src=dataUrl});
   const scale=Math.min(1,1440/img.width);
   const canvas=document.createElement('canvas');canvas.width=Math.round(img.width*scale);canvas.height=Math.round(img.height*scale);
   canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height);
   const compact=canvas.toDataURL('image/jpeg',.78);
   if(compact.length>3_500_000)throw new Error('Physical product image is too large. Please upload a smaller photo (under 2.5 MB).');
   sessionStorage.setItem('menmozhi_kiosk_garment',JSON.stringify({name:physicalImage.name,data:compact}));
   window.location.href=`/try-on?source=physical&mode=kiosk&view_mode=${kioskOutputMode==='four'?'four':'single'}`;
  }catch(e){setNotice(e.message||'Unable to pass the physical product image to Virtual Try-On.')}
 }
 function selectProduct(product){setSelected(product);setSelectedVariant(product?.variants?.find(v=>v.in_stock!==false)||product?.variants?.[0]||null);setDetailsOpen(false);setNotice('')}
 const fmtStock=p=>p?.in_stock===false?'Out of stock':(p?.stock!==undefined?(`${p.stock} available`):'In stock');

 return <main className="kiosk-shell" style={{'--kiosk-primary':branding.primary_color||'#075be7','--kiosk-accent':branding.accent_color||'#12d7ef'}}>
  <header className="kiosk-topbar">
   <div className="kiosk-brand">
    {branding.logo_url?<img src={photo(branding.logo_url)} alt={business.display_name||'Store logo'}/>:<span className="kiosk-brand-mark">M</span>}
    <span><b>{business.display_name||'Menmozhi Technologies'}</b><small>{business.tagline||'Virtual Try-On Experience'}</small></span>
   </div>
   <div className="kiosk-page-title"><small>IN-STORE EXPERIENCE</small><h1>Kiosk Mode</h1></div>
   <div className="kiosk-top-actions">
    {!token&&<button type="button" className="kiosk-new-visitor" title="End the previous guest and start a clean visitor session" onClick={async()=>{try{await api.delete('/tryon/guest/session');sessionStorage.removeItem('menmozhi_kiosk_person_front');sessionStorage.removeItem('menmozhi_kiosk_garment');setNotice('Previous visitor session ended. The next Try-On will start a fresh guest session.')}catch{setNotice('Unable to reset the previous visitor session. Please reload the kiosk.')}}}><RefreshCw size={17}/><span>New Visitor</span></button>}
    <button type="button" title="Camera and display settings" onClick={()=>setSettingsOpen(true)}><Settings size={22}/></button>
    <button type="button" title="Go to storefront" onClick={()=>{stopCamera();window.location.href='/'}}><Home size={22}/></button>
    <button type="button" title={token?'Return to workspace':'Sign in'} onClick={()=>{stopCamera();window.location.href=token?'/':'/login?mode=kiosk'}}>{token?<ArrowLeft size={22}/>:<LogIn size={22}/>}</button>
   </div>
  </header>

  <div className="kiosk-layout">
   <aside className="kiosk-product-rail">
    <div className="kiosk-rail-label"><span>SELECT A PRODUCT</span><b>{products.length}</b></div>
    <div className="kiosk-product-list">
     {products.map(p=><button type="button" key={p.id} className={selected?.id===p.id?'selected':''} onClick={()=>selectProduct(p)}>
      <span className="kiosk-product-thumb">{p.images?.[0]?.image_url?<img src={photo(p.images[0].image_url)} alt={p.name}/>:<ImageIcon size={24}/>}</span>
      <span className="kiosk-product-name"><b>{p.name}</b><small>{money(p.selling_price,currency)}</small></span>
      {selected?.id===p.id&&<span className="kiosk-selected-check"><Check size={13}/></span>}
     </button>)}
     {!products.length&&<div className="kiosk-loading">{loading?'Loading products…':'No published products found'}</div>}
    </div>
    <div className="kiosk-rail-controls"><button type="button" onClick={()=>document.querySelector('.kiosk-product-list')?.scrollBy({top:-300,behavior:'smooth'})} aria-label="Scroll products up"><ChevronLeft className="vertical-chevron" size={19}/></button><button type="button" onClick={()=>document.querySelector('.kiosk-product-list')?.scrollBy({top:300,behavior:'smooth'})} aria-label="Scroll products down"><ChevronRight className="vertical-chevron" size={19}/></button></div>
   </aside>

   <section className="kiosk-camera-column">
    <div className="kiosk-source-tabs">
     <button type="button" className={source==='catalogue'?'active':''} onClick={()=>{setSource('catalogue');setPhysicalImage(null)}}><ShoppingBag size={19}/> Use Catalog</button>
     <button type="button" className={source==='physical'?'active':''} onClick={()=>setSource('physical')}><Camera size={19}/> Use Physical Product</button>
    </div>
    {source==='physical'&&<div className="kiosk-physical-upload">
     <label><ImageIcon size={16}/> {physicalImage?physicalImage.name:'Upload a physical product reference'}<input type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>setPhysicalImage(e.target.files?.[0]||null)}/></label>
     {physicalImage&&<button type="button" onClick={()=>setPhysicalImage(null)}><X size={14}/> Clear</button>}
    </div>}
    <div className="kiosk-camera-stage">
     {stream?<video ref={video} autoPlay playsInline muted/>:<div className="kiosk-camera-placeholder"><span><Camera size={42}/></span><b>Live camera preview</b><p>Enable the in-store camera to begin the virtual fitting experience.</p><button type="button" onClick={()=>startCamera()} disabled={cameraBusy}>{cameraBusy?<RefreshCw className="spin"/>:<Camera size={18}/>} {cameraBusy?'Opening camera…':'Enable live camera'}</button></div>}
     <div className="kiosk-live-pill"><i/> {stream?'LIVE':'CAMERA OFF'}</div>
     {stream&&<button className="kiosk-camera-switch" type="button" onClick={switchCamera} title="Switch camera"><RotateCcw size={21}/></button>}
     <div className="kiosk-camera-guides" aria-hidden="true"><i/><b/><em/><span/></div>
     {selected&&<div className="kiosk-camera-selected-product"><img src={image||undefined} alt={selected.name}/><span><b>{selected.name}</b><small>{money(selected.selling_price,currency)}</small></span><button type="button" onClick={()=>setDetailsOpen(true)} aria-label="Product details"><Info size={18}/></button></div>}
    </div>
    <div className="kiosk-mode-actions">
     <button type="button" className={`kiosk-mode-pill ${kioskOutputMode==='single'?'chosen':''}`} onClick={()=>setKioskOutputMode('single')}> <span className="kiosk-user-icon">◉</span> Single View</button>
     <button type="button" className={`kiosk-mode-pill ${kioskOutputMode==='four'?'chosen':''}`} onClick={()=>setKioskOutputMode('four')}> <span className="kiosk-multi-icon">◎</span> Multiple Views <small>Front · Left · Right · Back</small></button>
    </div>
    <button type="button" className="kiosk-tryon-action" onClick={startTryOn} disabled={source==='catalogue'?!selected:!physicalImage}><Camera size={30}/> <b>TryOn Now</b><span>→</span></button>
    {!token&&<div className="kiosk-auth-hint">No sign-in required. Your fitting previews and credits stay with this kiosk browser session.</div>}
    {cameraError&&<div className="kiosk-camera-error">{cameraError}</div>}
   </section>

   <aside className="kiosk-product-panel">
    <div className="kiosk-panel-heading"><div><small>SELECTED ITEM</small><h2>{selected?.name||'Choose a product'}</h2></div><button type="button" onClick={()=>setDetailsOpen(true)} disabled={!selected} title="View product details"><Info size={19}/></button></div>
    {selected&&<>
     <div className="kiosk-featured-image">{image?<img src={image} alt={selected.name}/>:<ImageIcon size={42}/>}</div>
     <div className="kiosk-price-row"><span>Price</span><b>{money(selectedVariant?.selling_price||selected.selling_price,currency)}</b></div>
     {selected.mrp&&Number(selected.mrp)>Number(selected.selling_price)&&<div className="kiosk-mrp-row"><del>{money(selected.mrp,currency)}</del><span>Offer available</span></div>}
     {hasVariants&&<label className="kiosk-variant-select"><span>Choose product option</span><select value={selectedVariant?.id||''} onChange={e=>setSelectedVariant(selected.variants.find(v=>v.id===e.target.value)||null)}><option value="">Choose option</option>{selected.variants.map(v=><option key={v.id} value={v.id} disabled={v.in_stock===false}>{v.name||Object.values(v.attributes||{}).join(' / ')||v.sku||'Variant'}{v.selling_price?` · ${money(v.selling_price,currency)}`:''}{v.in_stock===false?' · Sold out':''}</option>)}</select></label>}
     <div className="kiosk-product-facts"><span><small>SKU</small><b>{selectedVariant?.sku||selected.sku||'—'}</b></span><span><small>STOCK</small><b>{fmtStock(selected)}</b></span></div>
     <p className="kiosk-product-description">{selected.description||'Explore this item in our collection and see how it looks with Virtual Try-On.'}</p>
     <div className="kiosk-purchase-actions"><button type="button" onClick={()=>addToCart()} disabled={!available}><ShoppingBag size={18}/> Add to Cart</button><button type="button" onClick={buyNow} disabled={!available}>Buy Now <span>→</span></button></div>
    </>}
    {notice&&<div className="kiosk-notice" onClick={()=>setNotice('')}>{notice} <b>×</b></div>}
    <div className="kiosk-panel-footer"><span><MonitorPlay size={15}/> MENMOZHI RETAIL</span><b>{cartCount} IN CART</b></div>
   </aside>
  </div>

  {detailsOpen&&selected&&<div className="kiosk-details-backdrop" role="dialog" aria-modal="true" aria-label="Product details">
   <section className="kiosk-details-dialog"><header><div><small>PRODUCT INFORMATION</small><h2>{selected.name}</h2></div><button type="button" onClick={()=>setDetailsOpen(false)} aria-label="Close details"><X size={21}/></button></header>
    <div className="kiosk-details-body"><div className="kiosk-details-image">{image?<img src={image} alt={selected.name}/>:<ImageIcon size={34}/>}</div><div><div className="kiosk-detail-price">{money(selectedVariant?.selling_price||selected.selling_price,currency)}</div><p>{selected.description||'No product description available.'}</p>{hasVariants&&<label className="kiosk-variant-select"><span>Choose product option</span><select value={selectedVariant?.id||''} onChange={e=>setSelectedVariant(selected.variants.find(v=>v.id===e.target.value)||null)}><option value="">Choose option</option>{selected.variants.map(v=><option key={v.id} value={v.id} disabled={v.in_stock===false}>{v.name||Object.values(v.attributes||{}).join(' / ')||v.sku||'Variant'}</option>)}</select></label>}<dl><dt>SKU</dt><dd>{selectedVariant?.sku||selected.sku||'—'}</dd><dt>Brand</dt><dd>{selected.brand||'—'}</dd><dt>Availability</dt><dd>{fmtStock(selected)}</dd>{Object.entries(selected.attributes||{}).map(([key,value])=><React.Fragment key={key}><dt>{key}</dt><dd>{String(value)}</dd></React.Fragment>)}</dl></div></div>
    <footer><button type="button" className="kiosk-secondary-action" onClick={()=>setDetailsOpen(false)}>Close</button><button type="button" className="kiosk-cart-action" onClick={()=>{if(needsVariant){setNotice('Choose a product option before adding it to cart.');return}addToCart();setDetailsOpen(false)}} disabled={!available}>Add to Cart</button><button type="button" className="kiosk-buy-action" onClick={buyNow} disabled={!available}>Buy Now</button></footer>
   </section>
  </div>}

  {settingsOpen&&<div className="kiosk-details-backdrop" role="dialog" aria-modal="true" aria-label="Kiosk settings">
   <section className="kiosk-settings-dialog"><header><h2>Camera settings</h2><button type="button" onClick={()=>setSettingsOpen(false)}><X size={20}/></button></header>
    <p>Choose the camera connected to this kiosk display.</p>
    <select value={deviceId} onChange={e=>{setDeviceId(e.target.value);startCamera(e.target.value)}}><option value="">Default camera</option>{devices.map((d,i)=><option key={d.deviceId||i} value={d.deviceId}>{d.label||`Camera ${i+1}`}</option>)}</select>
    <button className="kiosk-buy-action" type="button" onClick={()=>{stopCamera();setSettingsOpen(false)}}>Stop camera</button>
   </section>
  </div>}
 </main>;
}
