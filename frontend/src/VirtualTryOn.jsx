import {useEffect,useMemo,useRef,useState} from 'react';
import {api,useAuth} from './store/auth';
import {Sparkles,Camera,RefreshCw,AlertCircle,Download,Shirt,CheckCircle2,RotateCcw, X,Image as ImageIcon,Upload,Clock3,History,Layers,Info,ShoppingBag,Share2,Home,LogOut,Settings,CreditCard,Plus,ShieldCheck} from 'lucide-react';

const LABEL={front:'Front',back:'Back',left:'Left side',right:'Right side'};
const MAX=12*1024*1024;
const ALLOWED_MIME=['image/jpeg','image/png','image/webp'];

export default function VirtualTryOn(){
 const token=useAuth(s=>s.token);
 const kioskMode=new URLSearchParams(window.location.search).get('mode')==='kiosk';
 const guestMode=kioskMode&&!token;
 const initialViewMode=new URLSearchParams(window.location.search).get('view_mode')==='four'?'four':'single';
 const [guestSession,setGuestSession]=useState(null);
 const [guestBusy,setGuestBusy]=useState(false);
 const [processingConsent,setProcessingConsent]=useState(true);
 const [storageConsent,setStorageConsent]=useState(false);
 const [products,setProducts]=useState([]),[source,setSource]=useState(new URLSearchParams(window.location.search).get('product_id')?'catalogue':'physical'),[product,setProduct]=useState(new URLSearchParams(window.location.search).get('product_id')||''),[garment,setGarment]=useState(null),[photos,setPhotos]=useState({}),[views,setViews]=useState(initialViewMode==='four'?['front','back','left','right']:['front']),[outputMode,setOutputMode]=useState(initialViewMode);
 const [target,setTarget]=useState('front'),[stream,setStream]=useState(null),[camera,setCamera]=useState(false),[facing,setFacing]=useState('user'),video=useRef(null);
 const [consent,setConsent]=useState(null),[consentLoaded,setConsentLoaded]=useState(false),[usage,setUsage]=useState(null),[job,setJob]=useState(null),[resultSources,setResultSources]=useState({}),[error,setError]=useState(''),[busy,setBusy]=useState(false),[overlayOpen,setOverlayOpen]=useState(false);
 const [historyItems,setHistoryItems]=useState([]),[historySources,setHistorySources]=useState({}),[historyPage,setHistoryPage]=useState(1),[historyTotal,setHistoryTotal]=useState(0),[historyLoading,setHistoryLoading]=useState(false);
 const [historyFrom,setHistoryFrom]=useState(''),[historyTo,setHistoryTo]=useState('');
 const [topupOpen,setTopupOpen]=useState(false),[topupInput,setTopupInput]=useState('2'),[topupOutput,setTopupOutput]=useState('1'),[topupQuote,setTopupQuote]=useState(null),[topupBusy,setTopupBusy]=useState(false),[topupError,setTopupError]=useState(''),[topupPurchaseId,setTopupPurchaseId]=useState('');
 const [infoProduct,setInfoProduct]=useState(null),[productNotice,setProductNotice]=useState('');
 const [jobStartedAt,setJobStartedAt]=useState(0),[pollTimedOut,setPollTimedOut]=useState(false),[checkingStatus,setCheckingStatus]=useState(false);
 const uploadInputs=useRef({}),garmentUpload=useRef(null);
 const previewUrls=useMemo(()=>{const urls={};for(const [view,file] of Object.entries(photos))if(file)urls[view]=URL.createObjectURL(file);if(garment)urls.garment=URL.createObjectURL(garment);return urls},[photos,garment]);
 useEffect(()=>()=>Object.values(previewUrls).forEach(url=>URL.revokeObjectURL(url)),[previewUrls]);

 useEffect(()=>{
  api.get('/storefront/products?page_size=100').then(r=>setProducts((r.data.items||[]).filter(p=>p.vto_eligible))).catch(()=>setError('Unable to load products. Please refresh and try again.'));
  // Kiosk passes camera and physical-product images through session-only storage.
  try{
   const personSaved=sessionStorage.getItem('menmozhi_kiosk_person_front');
   if(personSaved){
    const personHandoff=JSON.parse(personSaved);sessionStorage.removeItem('menmozhi_kiosk_person_front');
    if(personHandoff?.data){
     fetch(personHandoff.data).then(r=>r.blob()).then(blob=>setPhotos(prev=>({...prev,front:new File([blob],personHandoff.name||'kiosk-customer-front.jpg',{type:'image/jpeg'})}))).catch(()=>setError('The kiosk camera photo could not be loaded. Please capture the front view again.'));
    }
   }
   const garmentSaved=sessionStorage.getItem('menmozhi_kiosk_garment');
   if(garmentSaved){
    const handoff=JSON.parse(garmentSaved);sessionStorage.removeItem('menmozhi_kiosk_garment');
    if(handoff?.data){
     fetch(handoff.data).then(r=>r.blob()).then(blob=>setGarment(new File([blob],handoff.name||'kiosk-garment.jpg',{type:'image/jpeg'}))).catch(()=>setError('The physical product image could not be loaded. Please upload it again.'));
    }
   }
  }catch{
   sessionStorage.removeItem('menmozhi_kiosk_garment');
   sessionStorage.removeItem('menmozhi_kiosk_person_front');
  }
 },[]);
 useEffect(()=>{
  let active=true;
  async function initialise(){
   setConsentLoaded(false);
   try{
    if(guestMode){
     const {data:guest}=await api.post('/tryon/guest/session');
     if(active)setGuestSession(guest);
    }
    const [consentResponse,usageResponse]=await Promise.all([
     api.get('/tryon/consent'),
     api.get('/tryon/me/usage'),
    ]);
    if(!active)return;
    setConsent(consentResponse.data);setUsage(usageResponse.data);
    await loadHistory(1);
   }catch(e){
    if(active)setError(e.response?.data?.detail||'Unable to start the Virtual Try-On session.');
   }finally{if(active)setConsentLoaded(true)}
  }
  initialise();
  return()=>{active=false};
 },[guestMode]);
 async function loadHistory(nextPage=1,clearDates=false){
  setHistoryLoading(true);
  try{
   const params={page:nextPage,page_size:4};
   if(!clearDates&&historyFrom)params.start_date=historyFrom;
   if(!clearDates&&historyTo)params.end_date=historyTo;
   const {data}=await api.get('/tryon/history',{params});
   setHistoryItems(data.items||[]);setHistoryPage(data.page||nextPage);setHistoryTotal(data.total||0);
  }catch(e){
   if(e.response?.status!==404)setError(e.response?.data?.detail||'Unable to load try-on history.');
  }finally{setHistoryLoading(false)}
 }
 useEffect(()=>{if(video.current&&stream){video.current.srcObject=stream;video.current.play?.().catch(()=>{})}},[stream,camera]);
 useEffect(()=>()=>stream?.getTracks().forEach(t=>t.stop()),[stream]);
 useEffect(()=>{
  const id=job?.job_id;
  if(!id||['succeeded','failed'].includes(job?.status))return;
  let active=true,terminal=false,fallback=false,controller=null,timer=null;
  let streamFailures=0;
  const deadline=(jobStartedAt||Date.now())+12*60*1000;
  const baseRaw=(import.meta.env.VITE_API_URL||'/api/v1');const base=baseRaw.endsWith('/')?baseRaw.slice(0,-1):baseRaw;
  const pause=ms=>new Promise(resolve=>{timer=setTimeout(resolve,ms)});
  function applyEvent(payload){
   if(!payload||payload.job_id!==id)return;
   setJob(previous=>previous?.job_id===id?({...previous,...payload}):previous);
   if(['succeeded','failed'].includes(payload.status))terminal=true;
   if(payload.status==='succeeded'||payload.status==='failed'){api.get('/tryon/me/usage').then(r=>setUsage(r.data)).catch(()=>{});loadHistory(1);}
  }
  async function readStream(){
   const token=useAuth.getState().token;
   controller=new AbortController();
   const response=await fetch(`${base}/tryon/jobs/${id}/events`,{
    method:'GET',credentials:'include',
    headers:{...(token?{Authorization:`Bearer ${token}`}:{}),Accept:'text/event-stream'},
    signal:controller.signal
   });
   if(!response.ok||!response.body)throw new Error(`Event stream unavailable (${response.status})`);
   const reader=response.body.getReader(),decoder=new TextDecoder();
   let buffer='';
   while(active&&!terminal){
    const {value,done}=await reader.read();
    if(done)break;
    buffer+=decoder.decode(value,{stream:true});
    let boundary;
    while((boundary=buffer.indexOf('\n\n'))>=0){
     const frame=buffer.slice(0,boundary);buffer=buffer.slice(boundary+2);
     const data=frame.split('\n').filter(line=>line.startsWith('data:')).map(line=>line.slice(5).trim()).join('\n');
     if(data){try{applyEvent(JSON.parse(data))}catch{}}
    }
   }
   try{reader.releaseLock()}catch{}
  }
  async function pollFallback(){
   fallback=true;
   while(active&&!terminal){
    if(Date.now()>=deadline){setPollTimedOut(true);return}
    try{const {data}=await api.get(`/tryon/jobs/${id}`);applyEvent(data)}
    catch{}
    if(!terminal)await pause(10000);
   }
  }
  async function connect(){
   while(active&&!terminal&&!fallback){
    try{await readStream();streamFailures=0;if(terminal)return;throw new Error('Event stream closed')}
    catch(error){
     if(!active||error?.name==='AbortError')return;
     streamFailures+=1;
     if(streamFailures>=3){pollFallback();return}
     await pause(Math.min(6000,1500*streamFailures));
    }
   }
  }
  connect();
  const deadlineTimer=setTimeout(()=>{if(active&&!terminal)setPollTimedOut(true)},Math.max(0,deadline-Date.now()));
  return()=>{active=false;clearTimeout(timer);clearTimeout(deadlineTimer);controller?.abort()};
 },[job?.job_id,job?.status]);
 useEffect(()=>{let active=true;const made=[];async function load(){const entries=await Promise.all(Object.entries(job?.result_urls||{}).map(async([view,url])=>{try{const r=await api.get(url,{responseType:'blob'});const objectUrl=URL.createObjectURL(r.data);made.push(objectUrl);return [view,objectUrl]}catch{return [view,'']}}));if(active)setResultSources(Object.fromEntries(entries.filter(([,url])=>url)))}if(job?.status==='succeeded')load();else setResultSources({});return()=>{active=false;made.forEach(URL.revokeObjectURL)}},[job?.status,job?.job_id,JSON.stringify(job?.result_urls||{})]);

 useEffect(()=>{
  let active=true;const created=[];
  async function loadThumbnails(){
   const rows=await Promise.all(historyItems.map(async item=>{
    const url=Object.values(item.result_urls||{})[0];
    if(!url)return [item.job_id,''];
    try{
     const response=await api.get(url,{responseType:'blob'});
     const objectUrl=URL.createObjectURL(response.data);
     if(active)created.push(objectUrl);else URL.revokeObjectURL(objectUrl);
     return [item.job_id,active?objectUrl:''];
    }catch{return [item.job_id,'']}
   }));
   if(active)setHistorySources(Object.fromEntries(rows.filter(([,url])=>url)));
  }
  loadThumbnails();
  return()=>{active=false;created.forEach(URL.revokeObjectURL)};
 },[historyItems]);
 async function openCamera(which,cameraFacing=facing){setError('');setTarget(which);try{stream?.getTracks().forEach(t=>t.stop());const media=await navigator.mediaDevices?.getUserMedia({audio:false,video:{facingMode:{ideal:cameraFacing},width:{ideal:1280},height:{ideal:1600},aspectRatio:{ideal:0.8}}});if(!media)throw new Error('Camera is unavailable. Please use HTTPS and allow camera access.');setStream(media);setCamera(true)}catch(e){setError(e.message||'Unable to open the camera. Check browser camera permission.')}}
 function closeCamera(){stream?.getTracks().forEach(t=>t.stop());setStream(null);setCamera(false)}
 function switchCamera(){const next=facing==='user'?'environment':'user';setFacing(next);stream?.getTracks().forEach(t=>t.stop());setStream(null);setCamera(false);setTimeout(()=>openCamera(target,next),80)}
 function capture(){const v=video.current;if(!v?.videoWidth){setError('Camera is still starting. Please wait a moment and try again.');return}const canvas=document.createElement('canvas');const maxW=1440,scale=Math.min(1,maxW/v.videoWidth);canvas.width=Math.round(v.videoWidth*scale);canvas.height=Math.round(v.videoHeight*scale);canvas.getContext('2d').drawImage(v,0,0,canvas.width,canvas.height);canvas.toBlob(blob=>{if(!blob){setError('Could not capture the image. Please try again.');return}const file=new File([blob],`${target}-${Date.now()}.jpg`,{type:'image/jpeg'});if(file.size>MAX){setError('Captured image is larger than 12 MB. Please try again.');return}if(target==='garment')setGarment(file);else setPhotos(prev=>({...prev,[target]:file}));setJob(null);setJobStartedAt(0);setPollTimedOut(false);setResultSources({});setError('');closeCamera()},'image/jpeg',.88)}
 function acceptImage(file,which){
  if(!file)return;
  if(!ALLOWED_MIME.includes(file.type)){setError('Please choose a JPG, PNG or WEBP image.');return}
  if(file.size>MAX){setError('Each image must be 12 MB or smaller.');return}
  if(which==='garment')setGarment(file);else setPhotos(prev=>({...prev,[which]:file}));
  setJob(null);setJobStartedAt(0);setPollTimedOut(false);setResultSources({});setError('');
 }
 async function checkJobStatus(){
  if(!job?.job_id)return;setCheckingStatus(true);
  try{const {data}=await api.get(`/tryon/jobs/${job.job_id}`);setJob(data);setPollTimedOut(false);if(['succeeded','failed'].includes(data.status))api.get('/tryon/me/usage').then(r=>setUsage(r.data)).catch(()=>{})}
  catch(e){setError(e.response?.data?.detail||'Unable to check the generation status. Please retry.')}
  finally{setCheckingStatus(false)}
 }
 function setViewMode(mode){const selected=mode==='four'?['front','back','left','right']:['front'];setOutputMode(mode);setViews(selected);setError('')}
 async function acceptPhotoConsent(){
  setGuestBusy(true);setError('');
  try{
   const {data}=await api.put('/tryon/consent',{ai_photo_processing:true,photo_server_storage:!!storageConsent});
   setConsent(data);
  }catch(e){setError(e.response?.data?.detail||'Unable to save your photo-processing permission.')}
  finally{setGuestBusy(false)}
 }
 function openCreditTopup(inputCount=Math.max(2,views.length*2),outputCount=Math.max(1,views.length)){
  setTopupInput(String(inputCount));setTopupOutput(String(outputCount));
  setTopupQuote(null);setTopupError('');setTopupPurchaseId('');
  setTopupOpen(true);
 }
 async function quoteCreditTopup(){
  setTopupBusy(true);setTopupError('');
  try{
   const {data}=await api.post('/tryon/credits/quote',{input_images:Number(topupInput),output_images:Number(topupOutput)});
   setTopupQuote(data);
  }catch(e){setTopupError(e.response?.data?.detail||'Please enter valid image counts.')}
  finally{setTopupBusy(false)}
 }
 async function payCreditTopup(){
  setTopupBusy(true);setTopupError('');
  try{
   const {data}=await api.post('/tryon/credits/orders',{input_images:Number(topupInput),output_images:Number(topupOutput)});
   setTopupPurchaseId(data.purchase_id);
   if(!window.Razorpay)throw new Error('Razorpay Checkout is not loaded. Refresh and try again.');
   const checkout=new window.Razorpay({
    key:data.razorpay.key_id,amount:data.razorpay.amount,currency:data.razorpay.currency,
    name:'Menmozhi Technologies',description:'Virtual Try-On image credits',order_id:data.razorpay.order_id,
    handler:async response=>{
     try{
      await api.post('/tryon/credits/verify',{purchase_id:data.purchase_id,razorpay_payment_id:response.razorpay_payment_id,razorpay_signature:response.razorpay_signature});
      const [usageResponse]=await Promise.all([api.get('/tryon/me/usage'),api.get('/tryon/credits/me')]);
      setUsage(usageResponse.data);setTopupQuote(null);setTopupOpen(false);
      setProductNotice('Payment verified. Your image credits are ready to use.');setError('');
     }catch(e){setTopupError(e.response?.data?.detail||'Payment received but verification is pending. Credits will appear after Razorpay confirms capture.')}
     finally{setTopupBusy(false)}
    },
    modal:{ondismiss:()=>setTopupBusy(false)},theme:{color:'#075be7'},
   });
   checkout.on('payment.failed',async()=>{
    try{await api.post('/tryon/credits/failure',{purchase_id:data.purchase_id})}catch{}
    setTopupBusy(false);setTopupError('Payment was not completed. No image credits have been added. You can retry.');
   });
   checkout.open();setTopupBusy(false);
  }catch(e){setTopupError(e.response?.data?.detail||e.message||'Unable to start the payment.');setTopupBusy(false)}
 }
 function addProductToCart(item){
  if(!item)return;
  if(item.in_stock===false){setProductNotice('This product is out of stock.');return}
  const line={key:`${item.id}:base`,id:item.id,variant_id:null,variant_name:'',name:item.name,sku:item.sku,price:item.selling_price,image:item.images?.[0]?.image_url||'',quantity:1};
  let old=[];try{old=JSON.parse(localStorage.getItem('menmozhi_shop_cart')||'[]')}catch{}
  const found=old.find(x=>x.key===line.key);
  const next=found?old.map(x=>x.key===line.key?{...x,quantity:Number(x.quantity||0)+1}:x):[...old,line];
  localStorage.setItem('menmozhi_shop_cart',JSON.stringify(next));
  api.post('/commerce/cart/items',{product_id:item.id,quantity:1}).catch(()=>{});
  setProductNotice(`${item.name} added to cart.`);
 }
 function buyProductNow(item){
  if(!item||item.in_stock===false)return;
  addProductToCart(item);
  window.setTimeout(()=>{window.location.href='/checkout'},80);
 }
 async function shareResult(view,url){
  try{
   const response=await fetch(url);const blob=await response.blob();
   const file=new File([blob],`menmozhi-tryon-${view}.png`,{type:blob.type||'image/png'});
   if(navigator.share&&(!navigator.canShare||navigator.canShare({files:[file]}))){
    await navigator.share({title:'Menmozhi Virtual Try-On',text:'My virtual fitting preview',files:[file]});
   }else if(navigator.clipboard){
    await navigator.clipboard.writeText('Created with Menmozhi Technologies Virtual Try-On.');
    setError('Share is not supported here. Brand credit copied to clipboard; use Download to share the image.');
   }
  }catch(e){if(e?.name!=='AbortError')setError('Unable to share from this browser. Please download the image instead.')}
 }
 function retryCurrent(){setJob(null);setOverlayOpen(false);setPollTimedOut(false);setResultSources({});setError('')}
 function openHistory(item){setJob(item);setJobStartedAt(item.created_at?new Date(item.created_at).getTime():Date.now());setPollTimedOut(false);setError('');setOverlayOpen(true)}
 async function submit(e){e.preventDefault();setError('');setBusy(true);try{
  if(!consent?.ai_photo_processing)throw new Error('Please accept the photo-processing permission before starting Virtual Try-On.');
  if(source==='catalogue'&&!product)throw new Error('Please select a catalogue product.');
  if(source==='physical'&&!garment)throw new Error('Please capture the garment first.');
  const missing=views.filter(v=>!photos[v]);if(!views.length||missing.length)throw new Error(`Please capture the selected customer view${missing.length>1?'s':''}: ${missing.map(v=>LABEL[v]).join(', ')}.`);
  const body=new FormData();if(source==='catalogue')body.append('product_id',product);else body.append('garment_image',garment);body.append('selected_views',JSON.stringify(views));views.forEach(v=>body.append('customer_images',photos[v]));
  const {data}=await api.post('/tryon/jobs',body,{headers:{'Content-Type':'multipart/form-data','Idempotency-Key':crypto.randomUUID()}});setJob(data);setJobStartedAt(Date.now());setPollTimedOut(false);setResultSources({});setOverlayOpen(true);loadHistory(1);api.get('/tryon/me/usage').then(r=>setUsage(r.data)).catch(()=>{});
 }catch(e){
  const detail=e.response?.data?.detail;
  const message=detail?.message||detail||e.message||'Unable to start Virtual Try-On. Please try again.';
  setError(message);
  if(detail?.top_up_required===true){
   openCreditTopup(Number(detail?.required_input_images||views.length),Number(detail?.required_output_images||views.length));
  }
 }finally{setBusy(false)}}
 const captured=views.length>0&&views.every(v=>photos[v]);
 const allowed=!!consent?.ai_photo_processing;
 const completed=views.filter(v=>photos[v]).length;
 const selectedProduct=products.find(p=>p.id===product);
 const selectedProductImage=selectedProduct?.images?.find(i=>i.is_primary)?.image_url||selectedProduct?.images?.[0]?.image_url||'';
 const selectedProductImageUrl=selectedProductImage?(selectedProductImage.startsWith('http')?selectedProductImage:new URL(selectedProductImage,window.location.origin).toString()):'';
 const availableViews=Number(usage?.available_views??(Number(usage?.remaining||0)+Number(usage?.ai_credits||0)));

 return <main className="tryon-page kiosk-tryon tryon-pro">
  <header className="tryon-pro-header">
   <div className="tryon-brand-lockup"><span className="tryon-brand-symbol">M</span><span><b>Menmozhi</b><small>Technologies</small></span></div>
   <div className="tryon-title-block"><span className="tryon-eyebrow"><Sparkles size={15}/> VIRTUAL FITTING ROOM</span><h1>Virtual Try-On</h1><p>See the look before you buy.</p></div>
   <div className="tryon-header-actions"><div className="tryon-credit-pill"><span>{guestMode?'Kiosk guest credits':usage?.is_unlimited_daily?'Super Admin allowance':usage?.is_wallet_only?'Allocated AI credits':'Daily images remaining'}</span><strong>{usage?.is_unlimited_daily?'Unlimited':guestMode?Number(usage?.available_views||0).toLocaleString('en-IN'):usage?.is_wallet_only?Number(usage?.available_views||0).toLocaleString('en-IN'):usage?usage.remaining:'—'} <small>{guestMode?'available views':usage?.is_unlimited_daily?'daily cap':usage?.is_wallet_only?'image views':'/ '+(usage?.daily_limit??'—')}</small></strong></div>{guestMode&&<span className="tryon-guest-pill">GUEST KIOSK · {guestSession?.guest_id?.slice(0,6)||'SESSION'}</span>}<button type="button" title="Home" onClick={()=>window.location.href='/'}><Home size={20}/></button>{guestMode?<button type="button" title="End this visitor session" onClick={async()=>{try{await api.delete('/tryon/guest/session')}finally{window.location.href='/kiosk'}}}><LogOut size={20}/></button>:<button type="button" title="Sign out" onClick={()=>useAuth.getState().logout().then(()=>window.location.href='/login')}><LogOut size={20}/></button>}</div>
  </header>
  {!consentLoaded?<div className="tryon-notice">Checking your account permissions…</div>:!allowed?<section className="tryon-consent-panel"><div className="tryon-consent-symbol"><ShieldCheck size={24}/></div><div className="tryon-consent-copy"><span className="tryon-eyebrow">PHOTO PRIVACY</span><h2>Before we create your look</h2><p>Your selected images are securely sent for processing to create your virtual fitting preview. You can continue without retaining original photos on this retailer server.</p><label><input type="checkbox" checked={processingConsent} onChange={e=>setProcessingConsent(e.target.checked)}/><span><b>I agree to photo processing for Virtual Try-On <em>Required</em></b><small>I understand my photo is processed to generate the requested preview.</small></span></label><label><input type="checkbox" checked={storageConsent} onChange={e=>setStorageConsent(e.target.checked)}/><span><b>Allow retailer to retain my original photos <em>Optional</em></b><small>When unchecked, originals are removed from application storage after processing.</small></span></label><button type="button" className="tryon-consent-accept" onClick={acceptPhotoConsent} disabled={!processingConsent||guestBusy}>{guestBusy?'Saving permission…':'Accept & continue'}</button></div></section>:null}
  <div className="tryon-product-rail" aria-label="Select a catalogue product">
   <div className="tryon-product-rail-title"><b>Choose your product</b><small>{products.length} virtual try-on items</small></div>
   <div className="tryon-product-strip">{products.map(p=><article className={`tryon-product-tile ${product===p.id&&source==='catalogue'?'selected':''}`} key={p.id}>
    <button type="button" className="tryon-product-select" onClick={()=>{setProduct(p.id);setSource('catalogue');setGarment(null);setProductNotice('')}}>
     <span className="tryon-product-tile-image">{p.images?.[0]?.image_url?<img src={p.images[0].image_url.startsWith('http')?p.images[0].image_url:new URL(p.images[0].image_url,window.location.origin).toString()} alt={p.name}/>:<ImageIcon size={22}/>}</span>
     <b>{p.name}</b><small>₹{Number(p.selling_price||0).toLocaleString('en-IN')}</small>
    </button>
    <button type="button" className="tryon-product-info" onClick={()=>setInfoProduct(p)} aria-label={`Product details for ${p.name}`} title="Price, details and SKU"><Info size={15}/></button>
    {product===p.id&&source==='catalogue'&&<span className="tryon-product-selected"><CheckCircle2 size={15}/></span>}
   </article>)}</div>
  </div>
  <div className="tryon-pro-grid"><aside className="tryon-product-rail-side" aria-label="Catalogue product selector"><div className="tryon-product-rail-side-heading"><span className="tryon-eyebrow">CATALOGUE</span><b>Choose a product</b><small>{products.length} available items</small></div><div className="tryon-product-mini-list">{products.map(p=><button type="button" key={p.id} className={product===p.id&&source==='catalogue'?'active':''} onClick={()=>{setProduct(p.id);setSource('catalogue');setGarment(null)}}><span>{p.images?.[0]?.image_url?<img src={p.images[0].image_url.startsWith('http')?p.images[0].image_url:new URL(p.images[0].image_url,window.location.origin).toString()} alt={p.name}/>:<ImageIcon size={19}/>}</span><b>{p.name}</b><small>₹{Number(p.selling_price||0).toLocaleString('en-IN')}</small>{product===p.id&&source==='catalogue'&&<CheckCircle2 size={14}/>}</button>)}</div><div className="tryon-product-rail-current"><b>{selectedProduct?.name||'Physical product'}</b><small>{selectedProduct?.sku||'Upload garment'}</small><button type="button" onClick={()=>selectedProduct&&setInfoProduct(selectedProduct)} disabled={!selectedProduct}><Info size={14}/> Product info</button></div></aside><section className="tryon-pro-main"><form onSubmit={submit}>
   <div className="tryon-pro-card"><div className="tryon-section-head"><span className="tryon-step-no">01</span><div><h2>Choose your garment</h2><p>Select an item from the collection or capture a garment in-store.</p></div></div>
    <div className="tryon-source-toggle"><button type="button" className={source==='catalogue'?'selected':''} onClick={()=>{setSource('catalogue');setGarment(null)}}><Shirt size={19}/> Catalogue item</button><button type="button" className={source==='physical'?'selected':''} onClick={()=>{setSource('physical');setProduct('')}}><Camera size={19}/> In-store garment</button></div>
    {source==='catalogue'?<div><label className="tryon-field"><span>Choose a product</span><select value={product} onChange={e=>setProduct(e.target.value)}><option value="">Select a product</option>{products.map(p=><option key={p.id} value={p.id}>{p.name}{p.sku?` · ${p.sku}`:''}</option>)}</select></label>{selectedProductImageUrl&&<div className="tryon-selected-product"><img src={selectedProductImageUrl} alt={selectedProduct?.name||'Selected product'}/><div><b>{selectedProduct?.name}</b><span>Selected catalogue product</span></div></div>}</div>:<div className="tryon-upload-row"><div className="tryon-upload-icon"><ImageIcon size={22}/></div><div className="tryon-upload-copy"><b>{garment?'Garment photo ready':'Capture or upload the garment'}</b><span>Show the complete garment clearly, from top to bottom.</span></div><button type="button" className={garment?'tryon-retake-btn':'tryon-capture-btn'} onClick={()=>openCamera('garment')}><Camera size={17}/>{garment?'Retake':'Open camera'}</button><button type="button" className="tryon-upload-btn" onClick={()=>garmentUpload.current?.click()}><Upload size={16}/> Upload</button><input ref={garmentUpload} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={e=>{acceptImage(e.target.files?.[0],'garment');e.target.value=''}}/></div>}
    {garment&&source==='physical'&&previewUrls.garment?<div className="tryon-photo-preview"><img src={previewUrls.garment} alt="Original garment upload"/><div><b>Original garment image</b><span>{garment.name||'Captured garment photo'}</span></div></div>:null}
    {garment&&source==='physical'?<div className="tryon-file-ready"><CheckCircle2 size={16}/> Garment captured successfully</div>:null}
   </div>
   <div className="tryon-pro-card"><div className="tryon-section-head"><span className="tryon-step-no">02</span><div><h2>Capture your photos</h2><p>Choose the angles you want to preview. One photo is needed for each selected angle.</p></div></div>
    <div className="tryon-view-options tryon-output-mode">
     <button type="button" className={outputMode==='single'?'chosen':''} onClick={()=>setViewMode('single')}><CheckCircle2 size={16}/> One image · Front</button>
     <button type="button" className={outputMode==='four'?'chosen':''} onClick={()=>setViewMode('four')}><Layers size={16}/> Four images · All views</button>
    </div>
    <p className="tryon-mode-hint">{outputMode==='single'?'One generated image using your front-facing photo.':'Four separately generated images using your front, back, left and right photos.'}</p>
    <div className="tryon-capture-list">{views.map(view=><div className="tryon-capture-item" key={view}><div className="tryon-capture-thumb">{previewUrls[view]?<img src={previewUrls[view]} alt={`${LABEL[view]} original photo`}/>:<Camera size={21}/>}</div><div className="tryon-capture-meta"><b>{LABEL[view]}</b><span>{photos[view]?(photos[view].name||'Photo ready to submit'):'No photo yet'}</span></div><button type="button" className={photos[view]?'tryon-retake-btn':'tryon-capture-btn'} onClick={()=>openCamera(view)}><Camera size={16}/>{photos[view]?'Retake':'Capture'}</button><button type="button" className="tryon-upload-btn" onClick={()=>uploadInputs.current[view]?.click()}><Upload size={15}/> Upload</button><input ref={el=>{uploadInputs.current[view]=el}} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={e=>{acceptImage(e.target.files?.[0],view);e.target.value=''}}/></div>)}</div>
    <div className="tryon-capture-progress"><div><span>{completed} of {views.length} photos captured</span><b>{views.length?Math.round(completed/views.length*100):0}%</b></div><div className="tryon-progress-track"><i style={{width:`${views.length?completed/views.length*100:0}%`}}/></div></div>
   </div>
   <div className="tryon-inline-camera">
    <div className="tryon-inline-camera-stage">
     {stream&&camera?<video ref={video} autoPlay playsInline muted/>:previewUrls[target]||previewUrls.front?<img src={previewUrls[target]||previewUrls.front} alt="Customer camera preview"/>:<div className="tryon-inline-camera-placeholder"><Camera size={31}/><b>Live camera preview</b><span>Enable the webcam or upload your front, back, left and right photos.</span><button type="button" onClick={()=>openCamera(target||'front')}><Camera size={16}/> Enable camera</button></div>}
     <span className={`tryon-inline-live ${stream&&camera?'on':''}`}><i/> {stream&&camera?'LIVE CAMERA':'CAMERA PREVIEW'}</span>
     {selectedProductImageUrl&&<div className="tryon-inline-product"><img src={selectedProductImageUrl} alt={selectedProduct?.name||'Selected product'}/><span><b>{selectedProduct?.name||'Selected product'}</b><small>SKU · {selectedProduct?.sku||'—'} · ₹{Number(selectedProduct?.selling_price||0).toLocaleString('en-IN')}</small></span><button type="button" onClick={()=>setInfoProduct(selectedProduct)} aria-label="View product information"><Info size={16}/></button></div>}
    </div>
    <div className="tryon-inline-camera-actions"><span>Capture target: <b>{target==='garment'?'Physical product':LABEL[target]}</b></span><div><button type="button" className="tryon-switch-camera-btn" onClick={()=>stream?switchCamera():openCamera(target||'front')}><RotateCcw size={15}/> {stream?'Switch camera':'Open webcam'}</button>{stream&&camera&&<><button type="button" className="tryon-capture-btn" onClick={capture}><Camera size={15}/> Capture</button><button type="button" className="tryon-close-camera-btn" onClick={closeCamera}><X size={15}/> Close camera</button></>}</div></div>
   </div>
   {error&&<div className="tryon-error"><AlertCircle size={18}/><span>{String(error)}</span></div>}
   <button className="tryon-generate-btn tryon-submit-btn" type="submit" disabled={busy||!allowed||!consentLoaded||!captured||(source==='catalogue'&&!product)||(source==='physical'&&!garment)||!usage||!!(job&&['queued','processing'].includes(job.status))}>{busy?<><RefreshCw className="spin"/> Preparing your look…</>:<><Sparkles size={19}/> TryOn Now</>}</button>
  </form></section>
  <aside className="tryon-pro-side">
   <div className="tryon-pro-card tryon-side-card"><span className="tryon-side-kicker">{usage?.is_unlimited_daily?'SUPER ADMIN ALLOWANCE':usage?.is_wallet_only?'ALLOCATED AI CREDITS':'YOUR DAILY ALLOWANCE'}</span><div className="tryon-allowance"><strong>{usage?.is_unlimited_daily?'∞':usage?.is_wallet_only?Number(usage?.available_views||0).toLocaleString('en-IN'):usage?.remaining??'—'}</strong><span>{usage?.is_unlimited_daily?'wallet-funded views':usage?.is_wallet_only?'available image views':'included images left today'}</span></div><div className="tryon-progress-track"><i style={{width:`${usage?.daily_limit?Math.min(100,(usage.used/usage.daily_limit)*100):0}%`}}/></div><small>{usage?.is_unlimited_daily?'Super Admin has no daily cap; every generated view uses one allocated AI credit.':usage?.is_wallet_only?'Retailer and staff accounts use allocated AI credits for every generated view. Customer accounts receive nine included views per day.':`${usage?.used??0} of ${usage?.daily_limit??9} daily included images used`}</small><div className="tryon-wallet-credit-line"><span>{usage?.is_wallet_only?'Available AI credits':'Additional allocated credits'}</span><b>{Number(usage?.ai_credits||0).toLocaleString('en-IN')}</b></div><div className="tryon-usage-summary"><div><span>Total Try-Ons</span><b>{Number(usage?.total_tryons||0).toLocaleString('en-IN')}</b></div><div><span>Successful outputs</span><b>{Number(usage?.total_output_images||0).toLocaleString('en-IN')}</b></div></div><button type="button" className="tryon-add-credits-btn" onClick={()=>openCreditTopup()}><CreditCard size={15}/> Add AI credits / Try-On now</button></div>
   <div className="tryon-pro-card tryon-history-card"><div className="tryon-section-head compact"><span className="tryon-results-icon"><History size={18}/></span><div><h2>Generation history</h2><p>{guestMode?'Recent previews saved to this kiosk session':'Recent previews for this account'}</p></div><button type="button" className="tryon-history-refresh" onClick={()=>loadHistory(1)} disabled={historyLoading} aria-label="Refresh history"><RefreshCw size={15}/></button></div>
    <div className="tryon-history-filters"><label>From<input type="date" value={historyFrom} max={historyTo||undefined} onChange={e=>setHistoryFrom(e.target.value)}/></label><label>To<input type="date" value={historyTo} min={historyFrom||undefined} onChange={e=>setHistoryTo(e.target.value)}/></label><button type="button" onClick={()=>loadHistory(1)} disabled={historyLoading}>Apply</button><button type="button" onClick={()=>{setHistoryFrom('');setHistoryTo('');loadHistory(1,true)}} disabled={historyLoading}>Clear</button></div>
    <div className="tryon-history-list">{historyItems.map(item=><div className="tryon-history-item" key={item.job_id}><div className="tryon-history-thumb">{historySources[item.job_id]?<img src={historySources[item.job_id]} alt="Saved try-on preview"/>:<ImageIcon size={20}/>}</div><div className="tryon-history-meta"><b>{item.product_name||'Virtual Try-On'}</b><span>{item.input_image_count||item.selected_views?.length||1} input · {item.output_image_count||item.selected_views?.length||1} output</span><small>{item.created_at?new Date(item.created_at).toLocaleString('en-IN'):''}</small></div><div className="tryon-history-actions"><span className={`tryon-history-status status-${item.status}`}>{item.status}</span><button type="button" className="btn btn-sm btn-outline-primary" onClick={()=>openHistory(item)}>View</button></div></div>)}
     {!historyItems.length&&<div className="text-center text-muted py-4 small">{historyLoading?'Loading history…':'No fitting previews have been generated yet.'}</div>}
    </div>
    <div className="tryon-history-pagination"><span>{historyTotal?(`${(historyPage-1)*4+1}–${Math.min(historyPage*4,historyTotal)} of ${historyTotal}`):'No records'}</span><div><button type="button" disabled={historyPage<=1||historyLoading} onClick={()=>loadHistory(historyPage-1)}>Previous</button><button type="button" disabled={historyPage*4>=historyTotal||historyLoading} onClick={()=>loadHistory(historyPage+1)}>View more</button></div></div>
   </div>
  </aside>
  {job&&overlayOpen&&<div className="tryon-result-overlay" role="dialog" aria-modal="true" aria-label="Virtual Try-On result">
   <section className="tryon-result-dialog">
    <div className="tryon-celebration-effects" aria-hidden="true"><i className="glitter-star star-one">✦</i><i className="glitter-star star-two">✧</i><i className="glitter-star star-three">✦</i><i className="glitter-orbit orbit-one"/><i className="glitter-orbit orbit-two"/><i className="glitter-scanner scanner-one"/><i className="glitter-scanner scanner-two"/><i className="glitter-dot dot-one"/><i className="glitter-dot dot-two"/><i className="glitter-dot dot-three"/></div>
    <header className="tryon-result-dialog-head"><div><span className="tryon-eyebrow"><Sparkles size={14}/> MENMOZHI VIRTUAL TRY-ON</span><h2>{job.status==='succeeded'?'Your fitting preview is ready':job.status==='failed'?'Generation could not be completed':'Creating your fitting preview'}</h2><p>{job.product_name||selectedProduct?.name||'Selected garment'} · {(job.selected_views||views).length} {(job.selected_views||views).length===1?'image':'images'}</p></div><button type="button" aria-label="Close fitting preview" onClick={()=>setOverlayOpen(false)}><X size={22}/></button></header>
    {job&&!['succeeded','failed'].includes(job.status)&&<><div className="tryon-generating"><span className="tryon-generating-spinner"><RefreshCw size={24}/></span><b>{job.status==='queued'?'Waiting for the processing worker':'Creating your look'}</b><p>{job.status==='queued'?'Your photos are safely queued. The generation worker has not picked up the request yet.':'Applying the selected catalogue item to your photo. Each selected view is processed separately.'}</p><div className="tryon-provider-status"><span className="tryon-status-dot"/>{job.provider_stage==='request_started'?'Image editing request started':job.provider_stage==='response_received'?'Image editing response received':job.provider_stage==='saving_results'?'Saving generated preview':job.provider_stage==='worker_started'?'Worker started · preparing reference images':'Waiting in queue · provider not contacted yet'}</div>{job.provider_current_view&&<small>Current view: {LABEL[job.provider_current_view]||job.provider_current_view}</small>}</div>
     <div className="tryon-source-preview-grid">{(job.selected_views||views).filter(v=>photos[v]&&previewUrls[v]).map(view=><div className="tryon-source-preview" key={view}><div className="tryon-scan-viewport"><img src={previewUrls[view]} alt={`${LABEL[view]} source photo`}/><span className="tryon-scan-beam"/><span className="tryon-sparkle sparkle-a">✦</span><span className="tryon-sparkle sparkle-b">✧</span><span className="tryon-scan-corner scan-corner-a"/><span className="tryon-scan-corner scan-corner-b"/></div><b>Source · {LABEL[view]}</b></div>)}</div>
     {pollTimedOut&&<div className="tryon-poll-timeout"><Clock3 size={18}/><div><b>Still waiting for completion</b><p>Automatic status checks paused after 12 minutes. Check that the Try-On worker is running, then check the status again.</p><button type="button" className="tryon-secondary-btn" onClick={checkJobStatus} disabled={checkingStatus}>{checkingStatus?'Checking…':'Check status now'}</button></div></div>}
    </>}
    {job.status==='failed'&&<div className="tryon-error"><AlertCircle size={18}/><span>{job.error||'Generation failed. Please try again.'}</span><button type="button" className="btn btn-outline-primary btn-sm ms-auto" onClick={()=>{setJob(null);setOverlayOpen(false);setPollTimedOut(false)}}>Try again</button></div>}
    {job.status==='succeeded'&&<><div className="tryon-result-gallery">{Object.entries(resultSources).map(([view,url])=><article className="tryon-result-tile" key={view}><b>{LABEL[view]||view}</b><img className="tryon-result-image" src={url} alt={`${view} virtual try-on result`}/><div className="tryon-result-item-actions"><a className="tryon-download-btn" href={url} download={`menmozhi-tryon-${view}.png`}><Download size={16}/> Download</a><button type="button" className="tryon-download-btn" onClick={()=>shareResult(view,url)}><Share2 size={15}/> Share</button></div></article>)}{!Object.keys(resultSources).length&&<div className="tryon-generating"><RefreshCw size={22} className="spin"/><b>Loading your saved result…</b></div>}</div><div className="tryon-result-bottom-actions"><button type="button" onClick={()=>setOverlayOpen(false)}><X size={16}/> Close preview</button><button type="button" onClick={retryCurrent}><RotateCcw size={16}/> Try Again</button></div></>}
   </section>
  </div>}
  {topupOpen&&<div className="tryon-product-info-backdrop tryon-credit-topup-backdrop" role="dialog" aria-modal="true" aria-label="Add Virtual Try-On image credits"><section className="tryon-credit-topup-dialog"><header><div><span className="tryon-eyebrow"><CreditCard size={14}/> SECURE IMAGE CREDIT TOP-UP</span><h2>Add AI credits / Try-On now</h2><p>Choose how many input and output images you want to add to this session/account.</p></div><button type="button" onClick={()=>setTopupOpen(false)} aria-label="Close credit top-up"><X size={20}/></button></header>
    <div className="tryon-credit-count-grid"><label>Input images<input type="number" min="1" max="500" step="1" value={topupInput} onChange={e=>{setTopupInput(e.target.value);setTopupQuote(null)}}/><small>Customer and garment source images</small></label><label>Output images<input type="number" min="1" max="500" step="1" value={topupOutput} onChange={e=>{setTopupOutput(e.target.value);setTopupQuote(null)}}/><small>Generated Try-On previews</small></label></div>
    <button type="button" className="tryon-quote-btn" onClick={quoteCreditTopup} disabled={topupBusy||!topupInput||!topupOutput}>{topupBusy?'Calculating…':'Calculate total'}</button>
    {topupQuote&&<div className="tryon-credit-quote"><div><span>Input images</span><b>{topupQuote.input_images}</b></div><div><span>Output images</span><b>{topupQuote.output_images}</b></div><div><span>Subtotal</span><b>₹{Number(topupQuote.subtotal).toFixed(2)}</b></div><div><span>GST ({topupQuote.gst_rate})</span><b>₹{Number(topupQuote.gst_amount).toFixed(2)}</b></div><div className="tryon-credit-total"><span>Total payable</span><b>₹{Number(topupQuote.total_amount).toFixed(2)}</b></div></div>}
    {topupError&&<div className="tryon-error" role="alert"><AlertCircle size={16}/>{topupError}</div>}
    <footer><button type="button" className="tryon-secondary-btn" onClick={()=>setTopupOpen(false)} disabled={topupBusy}>Cancel</button><button type="button" className="tryon-pay-credit-btn" onClick={payCreditTopup} disabled={!topupQuote||topupBusy}><CreditCard size={17}/> {topupBusy?'Opening payment…':'Pay securely with Razorpay'}</button></footer><small className="tryon-credit-payment-note">Credits are added only after Razorpay confirms the payment as captured. Failed or abandoned payments do not add credits.</small>{guestMode&&<small className="tryon-guest-credit-note">Guest purchases stay with this kiosk browser session for up to 30 days. Do not clear browser data or end this visitor session before using the credits.</small>}
   </section></div>}
  {infoProduct&&<div className="tryon-product-info-backdrop" role="dialog" aria-modal="true" aria-label="Catalogue product details"><section className="tryon-product-info-dialog"><header><div><span className="tryon-eyebrow">PRODUCT INFORMATION</span><h2>{infoProduct.name}</h2></div><button type="button" onClick={()=>setInfoProduct(null)} aria-label="Close product information"><X size={20}/></button></header><div className="tryon-product-info-body">{(infoProduct.images||[]).length>0&&<img src={(infoProduct.images[0].image_url||'').startsWith('http')?infoProduct.images[0].image_url:new URL(infoProduct.images[0].image_url,window.location.origin).toString()} alt={infoProduct.name}/>}<div><strong>₹{Number(infoProduct.selling_price||0).toLocaleString('en-IN')}</strong><p>{infoProduct.description||'No product description available.'}</p><dl><dt>SKU</dt><dd>{infoProduct.sku||'—'}</dd><dt>Brand</dt><dd>{infoProduct.brand||'—'}</dd><dt>Availability</dt><dd>{infoProduct.in_stock===false?'Out of stock':'In stock'}</dd></dl></div></div><div className="tryon-product-info-actions"><button type="button" onClick={()=>addProductToCart(infoProduct)} disabled={infoProduct.in_stock===false}><ShoppingBag size={16}/> Add to Cart</button><button type="button" onClick={()=>buyProductNow(infoProduct)} disabled={infoProduct.in_stock===false}>Buy Now →</button></div>{productNotice&&<p className="tryon-product-notice" onClick={()=>setProductNotice('')}>{productNotice}</p>}</section></div>}
 </div></main>;
}

