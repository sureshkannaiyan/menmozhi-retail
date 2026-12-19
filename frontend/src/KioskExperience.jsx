import React from 'react';
import {useEffect,useRef,useState} from 'react';
import {api,useAuth} from './store/auth';
import {
 ArrowLeft,Camera,Check,Home,Info,MonitorPlay,RefreshCw,
 RotateCcw,ShoppingBag,X,LogIn,Settings,Image as ImageIcon,Sparkles,Heart,
 Download,Share2,History,ShieldCheck,CreditCard,Layers,CheckCircle2,SlidersHorizontal,Expand,SwitchCamera,MoveDiagonal,Zap,Ruler
} from 'lucide-react';
import './storefront.css';
import {productImageUrl} from './utils/productMedia';

const money=(v,c='INR')=>new Intl.NumberFormat('en-IN',{style:'currency',currency:c,maximumFractionDigits:0}).format(Number(v||0));
const photo=productImageUrl;
const VIEW_LABEL={front:'Front',back:'Back',left:'Left',right:'Right'};
const VIEW_ORDER=['front','back','left','right'];
const MAX_IMAGE_BYTES=12*1024*1024;
const ALLOWED_IMAGE_TYPES=['image/jpeg','image/png','image/webp'];

function readLocalArray(key){
 try{const value=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(value)?value:[]}catch{return []}
}
function idempotencyKey(){
 if(window.crypto?.randomUUID)return window.crypto.randomUUID();
 return 'kiosk-'+Date.now()+'-'+Math.random().toString(16).slice(2);
}
const KIOSK_CAMERA_SIZE_KEY='menmozhi.kiosk.camera-size.v1';
function readKioskCameraSize(){
 try{
  const value=JSON.parse(localStorage.getItem(KIOSK_CAMERA_SIZE_KEY)||'null');
  if(value&&Number.isFinite(value.width)&&Number.isFinite(value.height)&&value.width>=240&&value.height>=220)return value;
 }catch{}
 return null;
}

export default function KioskExperience({tenantSlug=null}){
 const token=useAuth(s=>s.token);
 const storefrontParams={tenant_slug:tenantSlug||undefined};
 const kioskCartStorageKey='menmozhi_shop_cart:'+(tenantSlug||'default');
 const kioskWishlistStorageKey='menmozhi_shop_wishlist:'+(tenantSlug||'default');
 const video=useRef(null),cameraStage=useRef(null),cameraResizeDrag=useRef(null);
 const [config,setConfig]=useState({});
 const [products,setProducts]=useState([]);
 const [selected,setSelected]=useState(null);
 const [selectedVariant,setSelectedVariant]=useState(null);
 const [stream,setStream]=useState(null);
 const [cameraError,setCameraError]=useState('');
 const [cameraBusy,setCameraBusy]=useState(false);
 const [cameraResizeEnabled,setCameraResizeEnabled]=useState(false);
 const [cameraSize,setCameraSize]=useState(readKioskCameraSize);
 const cameraSizeRef=useRef(cameraSize);
 const [devices,setDevices]=useState([]);
 const [deviceId,setDeviceId]=useState('');
 const [settingsOpen,setSettingsOpen]=useState(false);
 const [notice,setNotice]=useState('');
 const [source,setSource]=useState('catalogue');
 const [outputMode,setOutputMode]=useState('single');
 const [captureTarget,setCaptureTarget]=useState('front');
 const [photos,setPhotos]=useState({});
 const [cartCount,setCartCount]=useState(()=>readLocalArray(kioskCartStorageKey).reduce((n,x)=>n+Number(x.quantity||0),0));
 const [wishlist,setWishlist]=useState(()=>readLocalArray(kioskWishlistStorageKey));
 const [loading,setLoading]=useState(true);

 // Try-On account/session, consent, credit and job state.
 const guestMode=!token;
 const [sessionReady,setSessionReady]=useState(false);
 const [consent,setConsent]=useState(null);
 const [processingConsent,setProcessingConsent]=useState(true);
 const [storageConsent,setStorageConsent]=useState(false);
 const [consentBusy,setConsentBusy]=useState(false);
 const [usage,setUsage]=useState(null);
 const [job,setJob]=useState(null);
 const [jobStartedAt,setJobStartedAt]=useState(0);
 const [tryonBusy,setTryonBusy]=useState(false);
 const [tryonError,setTryonError]=useState('');
 const [resultSources,setResultSources]=useState({});
 const [historyItems,setHistoryItems]=useState([]);
 const [historyBusy,setHistoryBusy]=useState(false);
 const [topupOpen,setTopupOpen]=useState(false);
 const [topupInput,setTopupInput]=useState('1');
 const [topupOutput,setTopupOutput]=useState('1');
 const [topupQuote,setTopupQuote]=useState(null);
 const [topupBusy,setTopupBusy]=useState(false);
 const [topupError,setTopupError]=useState('');
 const [productDetailsOpen,setProductDetailsOpen]=useState(false);
 const [selectProductPrompt,setSelectProductPrompt]=useState(false);

 useEffect(()=>{
  let active=true;
  Promise.all([
   api.get('/storefront/config',{params:storefrontParams}),
   api.get('/storefront/products',{params:{...storefrontParams,page:1,page_size:100,sort:'newest'}})
  ]).then(([cfg,items])=>{
   if(!active)return;
   const list=items.data.items||[];
   setConfig(cfg.data||{});
   setProducts(list);
   setSelected(null);
   setSelectedVariant(null);
  }).catch(()=>{if(active)setNotice('Unable to load the catalogue. Please refresh the kiosk.')})
   .finally(()=>{if(active)setLoading(false)});
  return()=>{active=false};
 },[]);

 async function refreshUsage(){
  try{const {data}=await api.get('/tryon/me/usage');setUsage(data);return data}
  catch(e){setTryonError(e.response?.data?.detail||'Unable to read the Try-On allowance.');return null}
 }
 async function loadHistory(){
  setHistoryBusy(true);
  try{const {data}=await api.get('/tryon/history',{params:{page:1,page_size:4}});setHistoryItems(data.items||[])}
  catch(e){if(e.response?.status!==404)setTryonError(e.response?.data?.detail||'Unable to load fitting history.')}
  finally{setHistoryBusy(false)}
 }
 async function initialiseTryOnSession(){
  setSessionReady(false);setTryonError('');
  try{
   if(!token)await api.post('/tryon/guest/session');
   const [consentResponse]=await Promise.all([
    api.get('/tryon/consent'),
    refreshUsage()
   ]);
   setConsent(consentResponse.data||{ai_photo_processing:false,photo_server_storage:false});
   setStorageConsent(!!consentResponse.data?.photo_server_storage);
   await loadHistory();
  }catch(e){setTryonError(e.response?.data?.detail||'Unable to start the kiosk Try-On session.')}
  finally{setSessionReady(true)}
 }
 useEffect(()=>{initialiseTryOnSession()},[token]);

 useEffect(()=>{
  if(!consent?.ai_photo_processing||stream||!sessionReady)return;
  startCamera();
 },[consent?.ai_photo_processing,sessionReady]);

 useEffect(()=>{
  if(video.current&&stream){
   video.current.srcObject=stream;
   video.current.play?.().catch(()=>{});
  }
 },[stream,job?.status]);

 useEffect(()=>()=>stream?.getTracks().forEach(t=>t.stop()),[stream]);
 function beginCameraResize(event){
  if(!cameraStage.current)return;
  event.preventDefault();event.stopPropagation();
  const rect=cameraStage.current.getBoundingClientRect();
  cameraResizeDrag.current={pointerId:event.pointerId,x:event.clientX,y:event.clientY,width:rect.width,height:rect.height};
  event.currentTarget.setPointerCapture?.(event.pointerId);
 }
 function moveCameraResize(event){
  const drag=cameraResizeDrag.current,stage=cameraStage.current;
  if(!drag||drag.pointerId!==event.pointerId||!stage)return;
  event.preventDefault();
  const availableWidth=stage.parentElement?.clientWidth||window.innerWidth;
  const minWidth=Math.min(260,availableWidth),maxWidth=Math.max(minWidth,availableWidth);
  const minHeight=220,maxHeight=Math.max(minHeight,Math.floor(window.innerHeight*.78));
  setCameraSize({
   width:Math.round(Math.max(minWidth,Math.min(maxWidth,drag.width+event.clientX-drag.x))),
   height:Math.round(Math.max(minHeight,Math.min(maxHeight,drag.height+event.clientY-drag.y)))
  });
 }
 function finishCameraResize(event){
  const drag=cameraResizeDrag.current,stage=cameraStage.current;
  if(!drag||!stage||(event?.pointerId!==undefined&&drag.pointerId!==event.pointerId))return;
  cameraResizeDrag.current=null;
  const rect=stage.getBoundingClientRect();
  const next={width:Math.round(rect.width),height:Math.round(rect.height)};
  if(next.width<Math.min(240,stage.parentElement?.clientWidth||240)||next.height<220)return;
  try{localStorage.setItem(KIOSK_CAMERA_SIZE_KEY,JSON.stringify(next))}catch{}
  cameraSizeRef.current=next;
  setCameraSize(next);
 }
 useEffect(()=>{cameraSizeRef.current=cameraSize},[cameraSize]);
 useEffect(()=>{
  const clampToViewport=()=>{
   const saved=cameraSizeRef.current,stage=cameraStage.current,parent=stage?.parentElement;
   if(!saved||!parent)return;
   const next={width:Math.min(saved.width,Math.max(240,parent.clientWidth)),height:Math.min(saved.height,Math.max(220,Math.floor(window.innerHeight*.78)))};
   if(next.width!==saved.width||next.height!==saved.height){
    setCameraSize(next);
    cameraSizeRef.current=next;
    try{localStorage.setItem(KIOSK_CAMERA_SIZE_KEY,JSON.stringify(next))}catch{}
   }
  };
  const frame=requestAnimationFrame(clampToViewport);
  window.addEventListener('resize',clampToViewport);
  return()=>{cancelAnimationFrame(frame);window.removeEventListener('resize',clampToViewport)};
 },[]);

 useEffect(()=>{
  if(!stream)return;
  navigator.mediaDevices?.enumerateDevices?.()
   .then(list=>setDevices(list.filter(d=>d.kind==='videoinput')))
   .catch(()=>{});
 },[stream]);

 const business=config.business||{};
 const shortBusinessName=String(business.display_name||'Menmozhi').trim().split(/\s+/)[0]||'Menmozhi';
 const branding=config.branding||{};
 useEffect(()=>{document.title=`${shortBusinessName} | Kiosk`;},[shortBusinessName]);
 const currency=config.currency||'INR';
 const image=photo(selectedVariant?.image_url||selected?.images?.find(x=>x.is_primary)?.image_url||selected?.images?.[0]?.image_url);
 const hasVariants=!!selected?.variants?.length;
 const available=selected?.in_stock!==false&&(selectedVariant?.in_stock!==false);
 const needsVariant=hasVariants&&!selectedVariant;
 const views=outputMode==='four'?VIEW_ORDER:['front'];
 const completedViews=views.filter(view=>!!photos[view]);
 const missingViews=views.filter(view=>!photos[view]);
 const currentView=views.includes(captureTarget)?captureTarget:(missingViews[0]||'front');
 const isGenerating=!!job&&['queued','processing'].includes(job.status);

 async function startCamera(nextDevice=deviceId){
  setCameraError('');setCameraBusy(true);
  try{
   if(!navigator.mediaDevices?.getUserMedia)throw new Error('Camera access is unavailable. Use HTTPS and allow camera permission.');
   stream?.getTracks().forEach(track=>track.stop());
   const constraints={audio:false,video:nextDevice
    ?{deviceId:{exact:nextDevice},width:{ideal:1920},height:{ideal:1080}}
    :{facingMode:{ideal:'user'},width:{ideal:1920},height:{ideal:1080}}};
   const next=await navigator.mediaDevices.getUserMedia(constraints);
   setStream(next);
   const actual=next.getVideoTracks()[0]?.getSettings?.().deviceId||nextDevice;
   if(actual)setDeviceId(actual);
  }catch(e){setCameraError(e.message||'Unable to open the camera. Check browser camera permission.')}
  finally{setCameraBusy(false)}
 }
 function stopCamera(){stream?.getTracks().forEach(track=>track.stop());setStream(null)}
 function switchCamera(){
  const index=devices.findIndex(device=>device.deviceId===deviceId);
  const next=devices.length?devices[(index+1+devices.length)%devices.length]:null;
  startCamera(next?.deviceId||'');
 }
 async function acceptPhotoConsent(){
  setConsentBusy(true);setTryonError('');
  try{
   const {data}=await api.put('/tryon/consent',{ai_photo_processing:true,photo_server_storage:!!storageConsent});
   setConsent(data);
  }catch(e){setTryonError(e.response?.data?.detail||'Unable to save photo-processing permission.')}
  finally{setConsentBusy(false)}
 }

 function captureView(view=currentView){
  const node=video.current;
  if(!stream||!node?.videoWidth||!node?.videoHeight){
   setTryonError('The live camera is not ready. Please wait for the camera preview.');
   return;
  }
  const scale=Math.min(1,1440/node.videoWidth);
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(node.videoWidth*scale));
  canvas.height=Math.max(1,Math.round(node.videoHeight*scale));
  const context=canvas.getContext('2d');
  if(!context){setTryonError('Unable to prepare the captured image.');return}
  context.drawImage(node,0,0,canvas.width,canvas.height);
  canvas.toBlob(blob=>{
   if(!blob){setTryonError('Unable to capture this view. Please try again.');return}
   const file=new File([blob],`kiosk-${view}-${Date.now()}.jpg`,{type:'image/jpeg'});
   if(file.size>MAX_IMAGE_BYTES){setTryonError('Captured image exceeds 12 MB. Please move closer and try again.');return}
   setPhotos(previous=>({...previous,[view]:file}));
   const nextViews=outputMode==='four'?VIEW_ORDER:['front'];
   const next=nextViews.find(candidate=>candidate!==view&&!photos[candidate])||nextViews.find(candidate=>!photos[candidate]&&candidate!==view);
   setCaptureTarget(next||view);
   setJob(null);setJobStartedAt(0);setResultSources({});
   setTryonError('');
  },'image/jpeg',.88);
 }
 function setMode(mode){
  setOutputMode(mode);
  const nextViews=mode==='four'?VIEW_ORDER:['front'];
  setCaptureTarget(nextViews.find(view=>!photos[view])||'front');
  setTryonError('');
 }
 function selectProduct(product){
  setSelected(product);
  setSelectedVariant(product?.variants?.find(v=>v.in_stock!==false)||product?.variants?.[0]||null);
  setProductDetailsOpen(false);setNotice('');setTryonError('');setSource('catalogue');setOutputMode('single');
  setJob(null);setPhotos({});
  setCaptureTarget('front');
 }

 async function addToCart(product=selected,quantity=1){
  const variant=product?.id===selected?.id?selectedVariant:null;
  if(!product||product.in_stock===false){setNotice('This product is currently out of stock.');return}
  if(product.variants?.length&&!variant){setNotice('Please choose a product option before adding it to cart.');setProductDetailsOpen(true);return}
  if(variant?.in_stock===false){setNotice('This product option is out of stock.');return}
  const key=`${product.id}:${variant?.id||'base'}`;
  const line={key,id:product.id,variant_id:variant?.id||null,variant_name:variant?.name||'',name:product.name,sku:variant?.sku||product.sku,price:variant?.selling_price||product.selling_price,image:variant?.image_url||product.images?.[0]?.image_url||'',quantity};
  const old=readLocalArray(kioskCartStorageKey);
  const found=old.find(item=>item.key===key);
  const next=found?old.map(item=>item.key===key?{...item,quantity:Number(item.quantity||0)+quantity}:item):[...old,line];
  localStorage.setItem(kioskCartStorageKey,JSON.stringify(next));
  setCartCount(next.reduce((n,item)=>n+Number(item.quantity||0),0));
  if(token){try{await api.post('/commerce/cart/items',{product_id:product.id,variant_id:variant?.id||null,quantity,tenant_slug:tenantSlug})}catch(e){setNotice(e.response?.data?.detail||'Added locally. Your cart will sync at checkout.')}}
  setNotice(`${product.name} added to cart`);
 }
 async function buyNow(){
  if(!selected||!available)return;
  if(needsVariant){setProductDetailsOpen(true);setNotice('Choose a product option before buying.');return}
  await addToCart(selected,1);
  window.location.assign('/checkout?tenant='+encodeURIComponent(tenantSlug||''));
 }
 function toggleWishlist(product=selected){
  if(!product)return;
  const saved=wishlist.includes(product.id);
  const next=saved?wishlist.filter(id=>id!==product.id):[...wishlist,product.id];
  setWishlist(next);localStorage.setItem(kioskWishlistStorageKey,JSON.stringify(next));
  if(token)api.post(`/commerce/wishlist/${product.id}`,{tenant_slug:tenantSlug}).then(({data})=>{
   setWishlist(items=>data.saved?[...new Set([...items,product.id])]:items.filter(id=>id!==product.id));
  }).catch(()=>setNotice('Wishlist saved locally; sign in again to sync it.'));
  setNotice(saved?'Removed from wishlist':'Added to wishlist');
 }
 async function startNewVisitor(){
  setTryonError('');setNotice('');stopCamera();setPhotos({});setJob(null);setResultSources({});
  try{
   if(!token)await api.delete('/tryon/guest/session');
   if(!token){await api.post('/tryon/guest/session')}
   setConsent(null);setSessionReady(false);
   const {data}=await api.get('/tryon/consent');setConsent(data);setStorageConsent(!!data.photo_server_storage);
   await refreshUsage();await loadHistory();setSessionReady(true);
  }catch(e){setSessionReady(true);setTryonError(e.response?.data?.detail||'Unable to start a new visitor session.')}
 }
 async function openTopup(inputCount,outputCount){
  setTopupInput(String(Math.max(1,inputCount)));
  setTopupOutput(String(Math.max(1,outputCount)));
  setTopupQuote(null);setTopupError('');setTopupOpen(true);
 }
 async function quoteTopup(){
  setTopupBusy(true);setTopupError('');
  try{const {data}=await api.post('/tryon/credits/quote',{input_images:Number(topupInput),output_images:Number(topupOutput)});setTopupQuote(data)}
  catch(e){setTopupError(e.response?.data?.detail||'Please enter valid image counts.')}
  finally{setTopupBusy(false)}
 }
 async function payTopup(){
  setTopupBusy(true);setTopupError('');
  try{
   const {data}=await api.post('/tryon/credits/orders',{input_images:Number(topupInput),output_images:Number(topupOutput)});
   if(!window.Razorpay)throw new Error('Razorpay Checkout is not loaded. Refresh and try again.');
   const checkout=new window.Razorpay({
    key:data.razorpay.key_id,amount:data.razorpay.amount,currency:data.razorpay.currency,
    name:'Menmozhi Technologies',description:'Virtual Try-On image credits',order_id:data.razorpay.order_id,
    handler:async response=>{
     try{
      await api.post('/tryon/credits/verify',{purchase_id:data.purchase_id,razorpay_payment_id:response.razorpay_payment_id,razorpay_signature:response.razorpay_signature});
      await refreshUsage();setTopupQuote(null);setTopupOpen(false);setTryonError('');setNotice('Payment verified. Your Try-On credits are ready.');
     }catch(e){setTopupError(e.response?.data?.detail||'Payment received but verification is pending. Credits will appear after Razorpay confirms capture.')}
     finally{setTopupBusy(false)}
    },
    modal:{ondismiss:()=>setTopupBusy(false)},theme:{color:'#075be7'}
   });
   checkout.on('payment.failed',async()=>{
    try{await api.post('/tryon/credits/failure',{purchase_id:data.purchase_id})}catch{}
    setTopupBusy(false);setTopupError('Payment was not completed. No image credits have been added.');
   });
   checkout.open();setTopupBusy(false);
  }catch(e){setTopupError(e.response?.data?.detail||e.message||'Unable to start payment.');setTopupBusy(false)}
 }
 async function backToLiveWebcam(){
   setTryonError('');setJob(null);setJobStartedAt(0);setResultSources({});
   const activeTracks=stream?.getVideoTracks?.().filter(track=>track.readyState==='live')||[];
   if(activeTracks.length)return;
   await startCamera(deviceId);
  }
  async function submitTryOn(){
  setTryonError('');
  if(source==='catalogue'&&!selected){setSelectProductPrompt(true);return}
  if(source==='catalogue'&&selected&&!selected.vto_eligible){setTryonError('This catalogue item is not enabled for Virtual Try-On. Choose another product or use In-store capture.');return}
  setTryonBusy(true);
  try{
   if(!consent?.ai_photo_processing)throw new Error('Accept photo-processing permission before starting Virtual Try-On.');
   const missing=views.filter(view=>!photos[view]);
   if(missing.length)throw new Error(`Capture the following views first: ${missing.map(view=>VIEW_LABEL[view]).join(', ')}.`);
   const body=new FormData();
   if(source==='catalogue')body.append('product_id',selected.id);
   if(tenantSlug)body.append('tenant_slug',tenantSlug);
   body.append('selected_views',JSON.stringify(views));
   views.forEach(view=>body.append('customer_images',photos[view]));
   const {data}=await api.post('/tryon/jobs',body,{headers:{'Idempotency-Key':idempotencyKey()}});
   setJob(data);setJobStartedAt(Date.now());setResultSources({});
   refreshUsage();loadHistory();
  }catch(e){
   const detail=e.response?.data?.detail;
   const message=typeof detail==='string'?detail:(detail?.message||e.message||'Unable to start Virtual Try-On.');
   setTryonError(message);
   if(detail?.top_up_required===true)openTopup(Number(detail.required_input_images||views.length),Number(detail.required_output_images||views.length));
  }finally{setTryonBusy(false)}
 }

 useEffect(()=>{
  if(job?.status!=='succeeded')return;
  let active=true;const made=[];
  const urls=job.result_urls||{};
  Promise.all(Object.entries(urls).map(async([view,url])=>{
   try{const {data}=await api.get(url,{responseType:'blob'});const objectUrl=URL.createObjectURL(data);made.push(objectUrl);return [view,objectUrl]}
   catch{return [view,'']}
  })).then(rows=>{if(active)setResultSources(Object.fromEntries(rows.filter(([,url])=>url)))});
  return()=>{active=false;made.forEach(URL.revokeObjectURL)};
 },[job?.job_id,job?.status,JSON.stringify(job?.result_urls||{})]);

 useEffect(()=>{
  const id=job?.job_id;
  if(!id||['succeeded','failed'].includes(job?.status))return;
  let active=true,timer=null;
  const deadline=(jobStartedAt||Date.now())+12*60*1000;
  async function poll(){
   if(!active)return;
   if(Date.now()>=deadline){setTryonError('This fitting is taking longer than expected. Check your history or retry the fitting.');return}
   try{
    const {data}=await api.get(`/tryon/jobs/${id}`);
    if(!active)return;
    setJob(previous=>previous?.job_id===id?({...previous,...data}):previous);
    if(['succeeded','failed'].includes(data.status)){
     refreshUsage();loadHistory();return;
    }
   }catch(e){
    if(e.response?.status===401||e.response?.status===403){setTryonError(e.response?.data?.detail||'Your kiosk Try-On session has expired. Start a new visitor.');return}
   }
   timer=setTimeout(poll,3500);
  }
  poll();
  return()=>{active=false;if(timer)clearTimeout(timer)};
 },[job?.job_id,job?.status]);

 const fmtStock=p=>p?.in_stock===false?'Out of stock':(p?.stock!==undefined?`${p.stock} available`:'In stock');
 const availableViews=Number(usage?.available_views??(Number(usage?.remaining||0)+Number(usage?.ai_credits||0)));

 return <main className="kiosk-shell mm-kiosk-v2" style={{'--kiosk-primary':branding.primary_color||'#075be7','--kiosk-accent':branding.accent_color||'#12d7ef'}}>
  <div className="kiosk-corner-actions" aria-label="Kiosk quick actions">
   {!token&&<button type="button" title="New visitor" aria-label="Start new visitor" onClick={startNewVisitor}><RefreshCw size={15}/></button>}
   <button type="button" title="Back to product list" aria-label="Back to product list" onClick={()=>{stopCamera();window.location.href=token?'/dashboard':tenantSlug?'/shop/'+encodeURIComponent(tenantSlug):'/shop'}}><ArrowLeft size={17}/></button>
   <button type="button" title="Camera settings" aria-label="Camera settings" onClick={()=>setSettingsOpen(true)}><Settings size={16}/></button>
   <button type="button" title="Go to home page" aria-label="Go to home page" onClick={()=>{stopCamera();window.location.href='/'}}><Home size={17}/></button>
  </div>

  <div className="kiosk-layout">
   <aside className="kiosk-product-rail">
    <div className="kiosk-rail-label"><span>SELECT A PRODUCT</span><b>{products.length}</b></div>
    <div className="kiosk-product-list">
     {products.map(p=><button type="button" key={p.id} aria-label={`Select ${p.name}`} title={p.name} className={selected?.id===p.id&&source==='catalogue'?'selected':''} onClick={()=>selectProduct(p)}>
      <span className="kiosk-product-thumb">{p.images?.[0]?.image_url?<img src={photo(p.images[0].image_url)} alt={p.name} loading="lazy" decoding="async"/>:<ImageIcon size={20}/>}</span><span className="kiosk-product-name"><b>{p.name}</b><small>{money(p.selling_price,config.currency||'INR')}</small></span>
      
      {selected?.id===p.id&&source==='catalogue'&&<><span className="kiosk-selected-check"><Check size={13}/></span><span className="kiosk-product-quick-actions"><button type="button" title="Add to cart" aria-label={`Add ${p.name} to cart`} onClick={e=>{e.stopPropagation();addToCart(p,1)}} disabled={p.in_stock===false}><ShoppingBag size={13}/></button><button type="button" title="Buy now" aria-label={`Buy ${p.name} now`} onClick={e=>{e.stopPropagation();buyNow()}} disabled={p.in_stock===false}><Zap size={13}/></button></span></>}
     </button>)}
     {!products.length&&<div className="kiosk-loading">{loading?'Loading products…':'No published products found'}</div>}
    </div>
    <button type="button" className={'kiosk-instore-capture '+(source==='physical'?'selected':'')} onClick={()=>{const next=source==='physical'?'catalogue':'physical';setSource(next);setOutputMode('single');setTryonError('');setJob(null);setPhotos({});setCaptureTarget('front');if(next==='catalogue'){setSelected(null);setSelectedVariant(null);}}}><Camera size={16}/> {source==='physical'?'Normal Try-On':'In-store capture'}</button>
   </aside>

   <section className="kiosk-camera-column">
    <div ref={cameraStage} style={cameraSize?{width:`${cameraSize.width}px`,height:`${cameraSize.height}px`}:undefined} className={`kiosk-camera-stage${cameraSize?' has-saved-size':''}${cameraResizeEnabled?' is-resizable':''}`}>
     <button type="button" className={`kiosk-camera-resize-toggle${cameraResizeEnabled?' active':''}`} aria-label={cameraResizeEnabled?'Finish adjusting webcam size':'Adjust webcam size'} title="Adjust preview size. When enabled, drag the lower-right corner; the size is saved in this browser." aria-pressed={cameraResizeEnabled} onClick={()=>setCameraResizeEnabled(value=>!value)}><SlidersHorizontal size={16}/></button>
     <button type="button" className="kiosk-camera-size-reset" title="Reset webcam size" aria-label="Reset webcam preview size" onClick={()=>{cameraResizeDrag.current=null;cameraSizeRef.current=null;try{localStorage.removeItem(KIOSK_CAMERA_SIZE_KEY)}catch{}setCameraResizeEnabled(false);setCameraSize(null)}}><Expand size={14}/></button>
     {cameraResizeEnabled&&<button type="button" className="kiosk-camera-resize-handle" title="Drag to resize the camera preview" aria-label="Drag to resize camera preview" onPointerDown={beginCameraResize} onPointerMove={moveCameraResize} onPointerUp={finishCameraResize} onPointerCancel={finishCameraResize}><MoveDiagonal size={15}/></button>}
     {consent?.ai_photo_processing&&stream&&<video ref={video} autoPlay playsInline muted/>}
     {!consent?.ai_photo_processing&&sessionReady?<div className="kiosk-consent-overlay">
      <span className="kiosk-consent-icon"><ShieldCheck size={26}/></span><small>PHOTO PRIVACY</small><b>Before we create your look</b>
      <p>Your photo is securely processed to generate the fitting preview. Original photos are not retained unless you allow it.</p>
      <label><input type="checkbox" checked={processingConsent} onChange={e=>setProcessingConsent(e.target.checked)}/><span>I agree to photo processing <em>Required</em></span></label>
      <label><input type="checkbox" checked={storageConsent} onChange={e=>setStorageConsent(e.target.checked)}/><span>Allow retailer to retain original photos <em>Optional</em></span></label>
      <button type="button" onClick={acceptPhotoConsent} disabled={!processingConsent||consentBusy}>{consentBusy?'Saving permission…':'Accept & continue'}</button>
     </div>:!sessionReady?<div className="kiosk-camera-placeholder"><RefreshCw className="spin" size={28}/><b>Preparing your fitting room…</b><p>Checking privacy permission and Try-On allowance.</p></div>:cameraBusy?<div className="kiosk-camera-placeholder"><RefreshCw className="spin" size={28}/><b>Opening live camera…</b></div>:cameraError?<div className="kiosk-camera-placeholder"><Camera size={30}/><b>Camera access is required</b><p>{cameraError}</p><button type="button" onClick={()=>startCamera()}>Retry camera</button></div>:
      isGenerating?<div className="kiosk-generation-stage">
       {stream&&<video ref={node=>{video.current=node;if(node&&stream){node.srcObject=stream;node.play?.().catch(()=>{})}}} autoPlay playsInline muted/>}
       <div className="kiosk-generation-effects" aria-hidden="true"><i className="scan-a"/><i className="scan-b"/><i className="scan-vertical-a"/><i className="scan-vertical-b"/></div>
       <div className="kiosk-generation-caption" role="status" aria-live="polite"><span className="kiosk-generation-caption-icon"><Sparkles size={15}/></span><b>{job.status==='queued'?'Preparing your fitting…':'Creating your look…'}</b><span>{job.provider_stage==='request_started'?'Refining garment and fit details':'Scanning your view and applying the selected item'}{job.provider_current_view?' · '+(VIEW_LABEL[job.provider_current_view]||job.provider_current_view):''}</span><i className="kiosk-generation-progress" aria-hidden="true"/></div>
      </div>:job?.status==='succeeded'?Object.keys(resultSources).length?<div className={'kiosk-stage-results '+(Object.keys(resultSources).length===1?'single':'multi')}><button type="button" className="kiosk-back-live-icon" onClick={backToLiveWebcam} title="Back to live camera" aria-label="Back to live camera"><Camera size={19}/></button><div className="kiosk-stage-result-grid">{Object.entries(resultSources).map(([view,url])=><article key={view}><b>{VIEW_LABEL[view]||view}</b><img src={url} alt={(VIEW_LABEL[view]||view)+' fitting preview'}/><div><a href={url} download={'menmozhi-tryon-'+view+'.png'}><Download size={13}/> Download</a><button type="button" onClick={async()=>{try{const response=await fetch(url);const blob=await response.blob();const file=new File([blob],'menmozhi-tryon-'+view+'.png',{type:blob.type||'image/png'});if(navigator.share&&(!navigator.canShare||navigator.canShare({files:[file]})))await navigator.share({title:'Menmozhi Virtual Try-On',files:[file]});else setTryonError('Download the image to share it from this device.')}catch(e){if(e.name!=='AbortError')setTryonError('Unable to share this preview.')}}}><Share2 size={13}/> Share</button></div></article>)}</div></div>:<div className="kiosk-camera-placeholder"><RefreshCw className="spin"/><b>Loading your fitting preview…</b></div>
      :job?.status==='failed'?<div className="kiosk-camera-placeholder kiosk-job-failed"><ImageIcon size={32}/><b>We couldn't complete this fitting</b><p>{job.error||'Please try capturing again.'}</p><button type="button" onClick={()=>{setJob(null);setPhotos({});setTryonError('')}}>Try again</button></div>
      :stream?<><span className="kiosk-live-pill"><i/> LIVE CAMERA</span></>:
      <div className="kiosk-camera-placeholder"><Camera size={30}/><b>Live camera preview</b><p>Allow photo processing and the webcam will start automatically.</p></div>}
     {stream&&consent?.ai_photo_processing&&!isGenerating&&job?.status!=='succeeded'&&job?.status!=='failed'&&<button className="kiosk-camera-switch" type="button" onClick={switchCamera} title="Switch camera" aria-label="Switch camera"><SwitchCamera size={16}/></button>}
    </div>
    {source==='physical'&&<div className="kiosk-physical-guidance" role="status"><span><Camera size={16}/></span><div><b>In-store garment capture</b><small>Hold the garment where you would wear it. Keep your face and the complete item visible in the camera frame.</small></div></div>}

    <div className="kiosk-capture-controls">
     <div className="kiosk-mode-actions">
      <button type="button" className={'kiosk-mode-pill '+(outputMode==='single'?'chosen':'')} onClick={()=>setMode('single')}><CheckCircle2 size={15}/> Front</button>
      <button type="button" className={'kiosk-mode-pill '+(outputMode==='four'?'chosen':'')} onClick={()=>setMode('four')}><Layers size={15}/> 4 Views</button>
     </div>
     {outputMode==='four'&&<><div className="kiosk-view-guide" role="status"><b>Step {VIEW_ORDER.indexOf(currentView)+1} of 4 · {VIEW_LABEL[currentView]} view</b><span>{({front:'Face the camera directly. Stand upright and keep your upper body clearly visible.',back:'Turn around so your back faces the camera. Keep the same distance from the camera.',left:'Turn your left side toward the camera. Keep your shoulders and side profile visible.',right:'Turn your right side toward the camera. Keep your shoulders and side profile visible.'})[currentView]}</span><small>{completedViews.length} of 4 views captured. Capture each angle in sequence; the next angle will be selected automatically.</small></div><div className="kiosk-view-steps">{VIEW_ORDER.map((view,index)=><button type="button" key={view} className={captureTarget===view?'active':photos[view]?'done':''} disabled={index>completedViews.length&&!photos[view]} onClick={()=>setCaptureTarget(view)}><span>{photos[view]?<Check size={12}/>:index+1}</span>{VIEW_LABEL[view]}</button>)}</div></>}
     <div className="kiosk-capture-actions">
      <button type="button" className="kiosk-capture-photo kiosk-capture-icon-only" title={photos[currentView]?'Retake captured view':`Capture ${VIEW_LABEL[currentView]} view`} aria-label={photos[currentView]?'Retake captured view':`Capture ${VIEW_LABEL[currentView]} view`} onClick={()=>captureView(currentView)} disabled={!stream||!consent?.ai_photo_processing||isGenerating||tryonBusy}><Camera size={24}/></button>
      <button type="button" className="kiosk-body-measurements-action" onClick={()=>setNotice('Body measurements are managed from the customer account profile.')} title="Body measurements" aria-label="Body measurements"><Ruler size={15}/><span>Body Measurements</span></button>
      <button type="button" className="kiosk-tryon-action" onClick={submitTryOn} disabled={!consent?.ai_photo_processing||!sessionReady||missingViews.length>0||tryonBusy||isGenerating||!stream}><Sparkles size={18}/><b>{tryonBusy?'Preparing…':isGenerating?'Generating…':'Try On'}</b><span>→</span></button>
     </div>
     {outputMode==='single'&&<small className="kiosk-capture-hint">{photos.front?'Front photo captured. Retake or press TryOn Now.':'Capture one front-facing photo before starting Try-On.'}</small>}
     {outputMode==='four'&&<small className="kiosk-capture-hint">{completedViews.length} of 4 views captured. Select each angle, turn accordingly and capture.</small>}
    </div>
    {tryonError&&<div className="kiosk-camera-error" role="alert">{tryonError}<button type="button" onClick={()=>setTryonError('')}>×</button></div>}
    {notice&&<div className="kiosk-notice" onClick={()=>setNotice('')}>{notice} <b>×</b></div>}
   </section>

   <aside className="kiosk-product-panel">
    {source==='catalogue'&&!selected?<div className="kiosk-no-product-panel"><span><ShoppingBag size={22}/></span><b>Choose a product</b><small>Select an item from the left catalogue to view its details and start a fitting.</small></div>:source==='catalogue'&&selected?<><div className="kiosk-panel-heading"><div><small>SELECTED ITEM</small><h2>{selected.name}</h2></div><button type="button" onClick={()=>setProductDetailsOpen(true)} title="Product details"><Info size={18}/></button></div>
     <div className="kiosk-featured-image">{image?<img src={image} alt={selected.name}/>:<ImageIcon size={32}/>}</div>
     <div className="kiosk-price-row"><span>Price</span><b>{money(selectedVariant?.selling_price||selected.selling_price,currency)}</b></div>
     {selected.mrp&&Number(selected.mrp)>Number(selected.selling_price)&&<div className="kiosk-mrp-row"><del>{money(selected.mrp,currency)}</del><span>Offer available</span></div>}
     {hasVariants&&<label className="kiosk-variant-select"><span>Choose product option</span><select value={selectedVariant?.id||''} onChange={e=>setSelectedVariant(selected.variants.find(v=>v.id===e.target.value)||null)}><option value="">Choose option</option>{selected.variants.map(variant=><option key={variant.id} value={variant.id} disabled={variant.in_stock===false}>{variant.name||Object.values(variant.attributes||{}).join(' / ')||variant.sku||'Variant'}{variant.selling_price?' · '+money(variant.selling_price,currency):''}{variant.in_stock===false?' · Sold out':''}</option>)}</select></label>}
     <div className="kiosk-product-facts"><span><small>SKU</small><b>{selectedVariant?.sku||selected.sku||'—'}</b></span><span><small>STOCK</small><b>{fmtStock(selected)}</b></span></div>
     <p className="kiosk-product-description">{selected.description||'Explore this item in our collection and see how it looks with Virtual Try-On.'}</p>
     <div className="kiosk-purchase-actions"><button type="button" onClick={()=>addToCart()} disabled={!available}><ShoppingBag size={16}/> Add to Cart</button><button type="button" onClick={buyNow} disabled={!available}>Buy Now <span>→</span></button></div>
     <button type="button" className="kiosk-wishlist-action" onClick={()=>toggleWishlist()}><Heart size={15} fill={wishlist.includes(selected.id)?'currentColor':'none'}/>{wishlist.includes(selected.id)?'Saved to wishlist':'Add to wishlist'}</button>
    </>:<div className="kiosk-physical-panel"><span><Camera size={23}/></span><small>IN-STORE CAPTURE</small><h2>Hold the garment in-frame</h2><p>Stand in front of the camera and hold the garment where it would be worn. The same camera photo captures you and the item.</p></div>}
    {notice&&<div className="kiosk-notice" onClick={()=>setNotice('')}>{notice} <b>×</b></div>}
    <div className="kiosk-allowance-mini"><span>{usage?.is_unlimited_daily?'Super Admin allowance':usage?.is_wallet_only?'Allocated AI credits':'Daily Try-On views'}</span><b>{usage?.is_unlimited_daily?'Unlimited':usage?.is_wallet_only?Number(usage?.available_views||0):usage?.remaining??'—'}</b><button type="button" onClick={()=>openTopup(source==='physical'?views.length:views.length*2,views.length)}><CreditCard size={13}/> Add credits</button></div>
    <button type="button" className="kiosk-cart-shortcut" onClick={()=>window.location.href='/checkout?tenant='+encodeURIComponent(tenantSlug||'')} disabled={cartCount===0}><ShoppingBag size={13}/><b>{cartCount} item{cartCount===1?'':'s'} in cart</b><span>Review cart →</span></button>
    <div className="kiosk-history-mini"><div className="kiosk-history-heading"><b><History size={14}/> Recent Try-Ons</b><button type="button" onClick={loadHistory} disabled={historyBusy}><RefreshCw size={13}/></button></div>{historyItems.slice(0,3).map(item=><button type="button" key={item.job_id} onClick={()=>setJob(item)}><span>{item.product_name||'In-store garment'}</span><small>{item.status} · {new Date(item.created_at).toLocaleDateString('en-IN')}</small></button>)}{!historyItems.length&&<small>No recent Try-Ons</small>}</div>
   </aside>
  </div>

  {selectProductPrompt&&<div className="kiosk-details-backdrop" role="dialog" aria-modal="true" aria-label="Select your product to try"><section className="kiosk-select-product-dialog"><button type="button" className="kiosk-select-product-close" aria-label="Close" onClick={()=>setSelectProductPrompt(false)}><X size={18}/></button><span><ShoppingBag size={24}/></span><h2>Select your product to try</h2><p>Choose a catalogue product from the left, or switch to In-store capture to try a garment you are holding.</p><div><button type="button" onClick={()=>setSelectProductPrompt(false)}>Choose a product</button><button type="button" onClick={()=>{setSource('physical');setSelected(null);setSelectedVariant(null);setSelectProductPrompt(false);setTryonError('')}}><Camera size={15}/> In-store capture</button></div></section></div>}
  {productDetailsOpen&&selected&&<div className="kiosk-details-backdrop" role="dialog" aria-modal="true" aria-label="Product details"><section className="kiosk-details-dialog"><header><div><small>PRODUCT INFORMATION</small><h2>{selected.name}</h2></div><button type="button" onClick={()=>setProductDetailsOpen(false)} aria-label="Close details"><X size={20}/></button></header><div className="kiosk-details-body"><div className="kiosk-details-image">{image?<img src={image} alt={selected.name}/>:<ImageIcon size={30}/>}</div><div><div className="kiosk-detail-price">{money(selectedVariant?.selling_price||selected.selling_price,currency)}</div><p>{selected.description||'No product description available.'}</p><dl><dt>SKU</dt><dd>{selectedVariant?.sku||selected.sku||'—'}</dd><dt>Availability</dt><dd>{fmtStock(selected)}</dd></dl></div></div><footer><button type="button" className="kiosk-secondary-action" onClick={()=>setProductDetailsOpen(false)}>Close</button><button type="button" className="kiosk-cart-action" onClick={()=>{addToCart();setProductDetailsOpen(false)}} disabled={!available}>Add to Cart</button><button type="button" className="kiosk-buy-action" onClick={buyNow} disabled={!available}>Buy Now</button></footer></section></div>}
  {topupOpen&&<div className="kiosk-details-backdrop" role="dialog" aria-modal="true" aria-label="Try-On credit top-up"><section className="kiosk-topup-dialog"><header><div><small>SECURE IMAGE CREDIT TOP-UP</small><h2>Add Try-On credits</h2></div><button type="button" onClick={()=>setTopupOpen(false)}><X size={19}/></button></header><div className="kiosk-topup-fields"><label>Input images<input type="number" min="1" max="500" value={topupInput} onChange={e=>{setTopupInput(e.target.value);setTopupQuote(null)}}/></label><label>Output images<input type="number" min="1" max="500" value={topupOutput} onChange={e=>{setTopupOutput(e.target.value);setTopupQuote(null)}}/></label></div><button type="button" className="kiosk-quote-button" onClick={quoteTopup} disabled={topupBusy}>{topupBusy?'Calculating…':'Calculate total'}</button>{topupQuote&&<div className="kiosk-topup-quote">{[['Input images',topupQuote.input_images],['Output images',topupQuote.output_images],['Subtotal','₹'+Number(topupQuote.subtotal).toFixed(2)],['GST','₹'+Number(topupQuote.gst_amount).toFixed(2)],['Total','₹'+Number(topupQuote.total_amount).toFixed(2)]].map(([label,value])=><div key={label}><span>{label}</span><b>{value}</b></div>)}</div>}{topupError&&<p className="kiosk-camera-error">{topupError}</p>}<footer><button type="button" onClick={()=>setTopupOpen(false)}>Cancel</button><button type="button" onClick={payTopup} disabled={!topupQuote||topupBusy}>Pay securely with Razorpay</button></footer></section></div>}
  {settingsOpen&&<div className="kiosk-details-backdrop" role="dialog" aria-modal="true" aria-label="Kiosk camera settings"><section className="kiosk-settings-dialog"><header><h2>Camera settings</h2><button type="button" onClick={()=>setSettingsOpen(false)}><X size={20}/></button></header><p>Choose the camera connected to this kiosk display.</p><select value={deviceId} onChange={e=>{setDeviceId(e.target.value);startCamera(e.target.value)}}><option value="">Default camera</option>{devices.map((device,index)=><option key={device.deviceId||index} value={device.deviceId}>{device.label||'Camera '+(index+1)}</option>)}</select><button className="kiosk-buy-action" type="button" onClick={()=>{startCamera(deviceId);setSettingsOpen(false)}}>Restart camera</button></section></div>}
 </main>;
}
