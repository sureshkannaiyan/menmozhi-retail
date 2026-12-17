import {useEffect,useMemo,useRef,useState} from 'react';
import {api,useAuth} from './store/auth';
import {productImageUrl} from './utils/productMedia';
import {Sparkles,Camera,RefreshCw,AlertCircle,Download,Shirt,CheckCircle2,RotateCcw, X,Image as ImageIcon,Upload,Clock3,History,Layers,Info,ShoppingBag,Share2,Home,LogOut,Settings,CreditCard,Plus,ShieldCheck,SlidersHorizontal,Expand,SwitchCamera,MoveDiagonal,Ruler} from 'lucide-react';

const LABEL={front:'Front',back:'Back',left:'Left side',right:'Right side'};
const MAX=12*1024*1024;
const ALLOWED_MIME=['image/jpeg','image/png','image/webp'];
const CAMERA_SIZE_KEY='menmozhi.tryon.customer-camera-size.v1';
function readCameraSize(){
 try{
  const value=JSON.parse(localStorage.getItem(CAMERA_SIZE_KEY)||'null');
  if(value&&Number.isFinite(value.width)&&Number.isFinite(value.height)&&value.width>=240&&value.height>=220)return value;
 }catch{}
 return null;
}

export default function VirtualTryOn({tenantSlug:initialTenantSlug=null}){
 const token=useAuth(s=>s.token),currentUser=useAuth(s=>s.user);
 const initialProductId=useRef(new URLSearchParams(window.location.search).get('product_id')||'');
 const tryonClickTracked=useRef(false);
 const [activeTenantSlug,setActiveTenantSlug]=useState(initialTenantSlug||'');
 const [tryonTenantOptions,setTryonTenantOptions]=useState([]),[tenantOptionsLoading,setTenantOptionsLoading]=useState(false);
 const isSuperAdmin=currentUser?.role==='super_admin';
 const isRetailAdmin=['admin','super_admin','manager','staff','end_user'].includes(currentUser?.role);
 const kioskMode=new URLSearchParams(window.location.search).get('mode')==='kiosk';
 const guestMode=kioskMode&&!token;
 const initialViewMode=new URLSearchParams(window.location.search).get('view_mode')==='four'?'four':'single';
 const [guestSession,setGuestSession]=useState(null);
 const [guestBusy,setGuestBusy]=useState(false);
 const [processingConsent,setProcessingConsent]=useState(true);
 const [storageConsent,setStorageConsent]=useState(false);
 const [products,setProducts]=useState([]),[source,setSource]=useState('catalogue'),[product,setProduct]=useState(new URLSearchParams(window.location.search).get('product_id')||''),[photos,setPhotos]=useState({}),[views,setViews]=useState(initialViewMode==='four'?['front','back','left','right']:['front']),[outputMode,setOutputMode]=useState(initialViewMode);
 const [target,setTarget]=useState('front'),[stream,setStream]=useState(null),[camera,setCamera]=useState(false),[showCapturedPreview,setShowCapturedPreview]=useState(false),[facing,setFacing]=useState('user'),[captureCountdown,setCaptureCountdown]=useState(0),video=useRef(null),cameraStage=useRef(null),captureTimer=useRef(null);
 const [cameraResizeEnabled,setCameraResizeEnabled]=useState(false),[cameraSize,setCameraSize]=useState(readCameraSize);
 const [consent,setConsent]=useState(null),[consentLoaded,setConsentLoaded]=useState(false),[usage,setUsage]=useState(null),[job,setJob]=useState(null),[resultSources,setResultSources]=useState({}),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [bodyMeasurements,setBodyMeasurements]=useState(null),[bodyMeasurementLoaded,setBodyMeasurementLoaded]=useState(false),[bodyMeasurementUnit,setBodyMeasurementUnit]=useState('cm'),[bodyPromptOpen,setBodyPromptOpen]=useState(false),[bodyPromptDismissed,setBodyPromptDismissed]=useState(false),[bodyEditOnly,setBodyEditOnly]=useState(false),[bodyDraft,setBodyDraft]=useState({});
 const [historyItems,setHistoryItems]=useState([]),[historySources,setHistorySources]=useState({}),[historyPage,setHistoryPage]=useState(1),[historyTotal,setHistoryTotal]=useState(0),[historyLoading,setHistoryLoading]=useState(false);
 const [historyFrom,setHistoryFrom]=useState(''),[historyTo,setHistoryTo]=useState('');
 const [historyModalOpen,setHistoryModalOpen]=useState(false),[historyFullImage,setHistoryFullImage]=useState('');
 const [topupOpen,setTopupOpen]=useState(false),[topupInput,setTopupInput]=useState('2'),[topupOutput,setTopupOutput]=useState('1'),[topupQuote,setTopupQuote]=useState(null),[topupBusy,setTopupBusy]=useState(false),[topupError,setTopupError]=useState(''),[topupPurchaseId,setTopupPurchaseId]=useState('');
 const [infoProduct,setInfoProduct]=useState(null),[productNotice,setProductNotice]=useState('');
 const [selectProductPrompt,setSelectProductPrompt]=useState(false);
 const [jobStartedAt,setJobStartedAt]=useState(0),[pollTimedOut,setPollTimedOut]=useState(false),[checkingStatus,setCheckingStatus]=useState(false);
 const uploadInputs=useRef({});
 const cameraResizeDrag=useRef(null),cameraSizeRef=useRef(cameraSize);
 const previewUrls=useMemo(()=>{const urls={};for(const [view,file] of Object.entries(photos))if(file)urls[view]=URL.createObjectURL(file);return urls},[photos]);
 useEffect(()=>()=>Object.values(previewUrls).forEach(url=>URL.revokeObjectURL(url)),[previewUrls]);
 useEffect(()=>{if(!token||currentUser?.role!=='customer')return;api.get('/profile/body-measurements').then(({data})=>{const values=data.measurements||{};setBodyMeasurements(Object.keys(values).length?values:null);setBodyMeasurementUnit(data.unit||'cm');setBodyDraft(values);setBodyMeasurementLoaded(true)}).catch(()=>{setBodyMeasurements(null);setBodyMeasurementLoaded(true)})},[token,currentUser?.id]);

 useEffect(()=>{
  if(!activeTenantSlug){setProducts([]);return}
  let alive=true;
  api.get('/storefront/products',{params:{page_size:100,tenant_slug:activeTenantSlug}}).then(r=>{if(alive){setProducts((r.data.items||[]).filter(p=>p.vto_eligible));setError('')}}).catch(e=>{if(alive)setError(e.response?.data?.detail||'Unable to load products. Please refresh and try again.')});
  // Kiosk passes camera and physical-product images through session-only storage.
  try{
   const personSaved=sessionStorage.getItem('menmozhi_kiosk_person_front');
   if(personSaved){
    const personHandoff=JSON.parse(personSaved);sessionStorage.removeItem('menmozhi_kiosk_person_front');
    if(personHandoff?.data){
     fetch(personHandoff.data).then(r=>r.blob()).then(blob=>setPhotos(prev=>({...prev,front:new File([blob],personHandoff.name||'kiosk-customer-front.jpg',{type:'image/jpeg'})}))).catch(()=>setError('The kiosk camera photo could not be loaded. Please capture the front view again.'));
    }
   }
   // Remove any legacy separate-garment handoff; physical Try-On now uses the customer frame.
   sessionStorage.removeItem('menmozhi_kiosk_garment');
  }catch{
   sessionStorage.removeItem('menmozhi_kiosk_garment');
   sessionStorage.removeItem('menmozhi_kiosk_person_front');
  }
 },[activeTenantSlug]);
 useEffect(()=>{
  if(initialTenantSlug){setActiveTenantSlug(initialTenantSlug);return}
  if(currentUser&&currentUser.role!=='super_admin'){
   api.get('/storefront/current-tenant')
    .then(({data})=>setActiveTenantSlug(data.slug||''))
    .catch(e=>setError(e.response?.data?.detail||'Unable to identify your retailer store.'));
  }
 },[initialTenantSlug,currentUser?.id]);
 useEffect(()=>{
  if(!isSuperAdmin)return;
  let alive=true;setTenantOptionsLoading(true);
  api.get('/storefront/admin/tenants').then(({data})=>{
   if(!alive)return;
   const options=(data.items||[]).filter(t=>t.status==='active'&&t.account_enabled!==false&&!t.deleted_at&&t.virtual_tryon_enabled);
   setTryonTenantOptions(options);
   setActiveTenantSlug(current=>options.some(t=>t.slug===current)?current:'');
  }).catch(e=>{if(alive)setError(e.response?.data?.detail||'Unable to load retailer workspaces for Virtual Try-On.')})
   .finally(()=>{if(alive)setTenantOptionsLoading(false)});
  return()=>{alive=false};
 },[isSuperAdmin]);
 function chooseTryonTenant(slug){
  setActiveTenantSlug(slug);setProduct('');setSource('catalogue');setPhotos({});setJob(null);setResultSources({});setError('');
  const url=new URL(window.location.href);if(slug)url.searchParams.set('tenant',slug);else url.searchParams.delete('tenant');window.history.replaceState({},'',url);
 }
 useEffect(()=>{
  const id=initialProductId.current;
  if(!id||tryonClickTracked.current||(guestMode&&!guestSession))return;
  tryonClickTracked.current=true;
  api.post('/tryon/track-click',{product_id:id,source:'product_detail_tryon',tenant_slug:activeTenantSlug||undefined}).catch(()=>{});
 },[guestMode,guestSession,activeTenantSlug]);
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
   const params={page:nextPage,page_size:20};
   if(!clearDates&&historyFrom)params.start_date=historyFrom;
   if(!clearDates&&historyTo)params.end_date=historyTo;
   const {data}=await api.get('/tryon/history',{params});
   setHistoryItems(data.items||[]);setHistoryPage(data.page||nextPage);setHistoryTotal(data.total||0);
  }catch(e){
   if(e.response?.status!==404)setError(e.response?.data?.detail||'Unable to load try-on history.');
  }finally{setHistoryLoading(false)}
 }
 useEffect(()=>{if(video.current&&stream){video.current.srcObject=stream;video.current.play?.().catch(()=>{})}},[stream,camera]);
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
  const next={
   width:Math.round(Math.max(minWidth,Math.min(maxWidth,drag.width+event.clientX-drag.x))),
   height:Math.round(Math.max(minHeight,Math.min(maxHeight,drag.height+event.clientY-drag.y)))
  };
  setCameraSize(next);
 }
 function finishCameraResize(event){
  const drag=cameraResizeDrag.current,stage=cameraStage.current;
  if(!drag||!stage||(event?.pointerId!==undefined&&drag.pointerId!==event.pointerId))return;
  cameraResizeDrag.current=null;
  const rect=stage.getBoundingClientRect();
  const next={width:Math.round(rect.width),height:Math.round(rect.height)};
  if(next.width<Math.min(240,stage.parentElement?.clientWidth||240)||next.height<220)return;
  try{localStorage.setItem(CAMERA_SIZE_KEY,JSON.stringify(next))}catch{}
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
    try{localStorage.setItem(CAMERA_SIZE_KEY,JSON.stringify(next))}catch{}
   }
  };
  const frame=requestAnimationFrame(clampToViewport);
  window.addEventListener('resize',clampToViewport);
  return()=>{cancelAnimationFrame(frame);window.removeEventListener('resize',clampToViewport)};
 },[]);
 
 useEffect(()=>()=>{if(captureTimer.current)clearTimeout(captureTimer.current);stream?.getTracks().forEach(t=>t.stop())},[stream]);
 useEffect(()=>{
  if(!stream)return;
  const tracks=stream.getVideoTracks();
  const onEnded=()=>setCamera(false);
  tracks.forEach(track=>track.addEventListener('ended',onEnded));
  const onVisibility=()=>{
   if(document.visibilityState!=='visible')return;
   const live=tracks.some(track=>track.readyState==='live');
   if(live){setCamera(true);if(video.current){video.current.srcObject=stream;video.current.play?.().catch(()=>{})}}
   else setCamera(false);
  };
  document.addEventListener('visibilitychange',onVisibility);
  return()=>{tracks.forEach(track=>track.removeEventListener('ended',onEnded));document.removeEventListener('visibilitychange',onVisibility)};
 },[stream]);
 useEffect(()=>{
  if(!consentLoaded||!consent?.ai_photo_processing||stream)return;
  let cancelled=false;
  (async()=>{
   try{
    const media=await navigator.mediaDevices?.getUserMedia({audio:false,video:{facingMode:{ideal:facing},width:{ideal:1280},height:{ideal:900}}});
    if(!media)throw new Error('Camera is unavailable. Please use HTTPS and allow camera access.');
    if(cancelled){media.getTracks().forEach(t=>t.stop());return}
    setStream(media);setCamera(true);
   }catch(e){if(!cancelled)setError(e.message||'Allow camera access in your browser to continue.')}
  })();
  return()=>{cancelled=true};
 },[consentLoaded,consent?.ai_photo_processing]);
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
   if(payload.status==='succeeded')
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
 async function openCamera(which,cameraFacing=facing){
  setTarget(which);setShowCapturedPreview(false);setError('');
  const activeTracks=stream?.getVideoTracks?.().filter(track=>track.readyState==='live')||[];
  if(activeTracks.length){setCamera(true);return}
  stream?.getTracks?.().forEach(track=>track.stop());
  if(stream){setStream(null);setCamera(false)}
  try{
   const media=await navigator.mediaDevices?.getUserMedia({audio:false,video:{facingMode:{ideal:cameraFacing},width:{ideal:1280},height:{ideal:900}}});
   if(!media)throw new Error('Camera is unavailable. Please use HTTPS and allow camera access.');
   setStream(media);setCamera(true);
  }catch(e){setError(e.message||'Unable to access the camera. Allow camera permission in your browser.')}
 }
 function switchCamera(){
  const next=facing==='user'?'environment':'user';setFacing(next);
  stream?.getTracks().forEach(t=>t.stop());setStream(null);setCamera(false);
  setTimeout(()=>openCamera(target,next),80);
 }
 function capture(which=target){
  if(captureTimer.current){clearTimeout(captureTimer.current);captureTimer.current=null}
  setCaptureCountdown(0);
  const activeVideo=video.current;
  if(!activeVideo||activeVideo.readyState<2||!activeVideo.videoWidth){
   setCamera(true);
   let attempts=0;
   const retry=()=>{attempts+=1;const ready=video.current;if(ready&&ready.readyState>=2&&ready.videoWidth){capture(which);return}if(attempts<12){captureTimer.current=setTimeout(retry,180)}else{setError('Camera preview is still starting. Please wait for the live image and tap Capture again.')}};
   captureTimer.current=setTimeout(retry,180);
   return;
  }
  setTarget(which);
  const canvas=document.createElement('canvas'),maxW=1440,scale=Math.min(1,maxW/activeVideo.videoWidth);
  canvas.width=Math.round(activeVideo.videoWidth*scale);canvas.height=Math.round(activeVideo.videoHeight*scale);
  const ctx=canvas.getContext('2d');
  if(!ctx){setError('Unable to prepare the camera image.');return}
  ctx.drawImage(activeVideo,0,0,canvas.width,canvas.height);
  canvas.toBlob(blob=>{
   if(!blob){setError('Could not capture the image. Please try again.');return}
   const file=new File([blob],which+'-'+Date.now()+'.jpg',{type:'image/jpeg'});
   if(file.size>MAX){setError('Captured image is larger than 12 MB. Please try again.');return}
   setPhotos(prev=>({...prev,[which]:file}));
   setShowCapturedPreview(true);setCamera(false); // Show the captured image; keep camera tracks warm for retake.
   setJob(null);setJobStartedAt(0);setPollTimedOut(false);setResultSources({});setError('');
  },'image/jpeg',.88);
 }
 function startCaptureCountdown(which=target){
  if(captureTimer.current)clearTimeout(captureTimer.current);
  setTarget(which);setError('');
  const live=stream?.getVideoTracks?.().some(track=>track.readyState==='live');
  if(!live){openCamera(which);return}
  setCamera(true);setCaptureCountdown(3);
  const tick=(remaining)=>{
   captureTimer.current=setTimeout(()=>{
    if(remaining<=1){captureTimer.current=null;setCaptureCountdown(0);capture(which);return}
    setCaptureCountdown(remaining-1);tick(remaining-1);
   },1000);
  };
  tick(3);
 }
 function acceptImage(file,which){
  if(!file)return;
  if(!ALLOWED_MIME.includes(file.type)){setError('Please choose a JPG, PNG or WEBP image.');return}
  if(file.size>MAX){setError('Each image must be 12 MB or smaller.');return}
  setPhotos(prev=>({...prev,[which]:file}));
  setShowCapturedPreview(true);setCamera(false); // Keep camera stream alive while showing the uploaded photo.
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
 function openCreditTopup(inputCount=Math.max(source==='physical'?1:2,views.length*(source==='physical'?1:2)),outputCount=Math.max(1,views.length)){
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
 async function addProductToCart(item){
  if(!item)return false;
  if(item.in_stock===false){setProductNotice('This product is out of stock.');return false}
  const line={key:`${item.id}:base`,id:item.id,variant_id:null,variant_name:'',name:item.name,sku:item.sku,price:item.selling_price,image:item.images?.[0]?.image_url||'',quantity:1};
  let old=[];try{old=JSON.parse(localStorage.getItem('menmozhi_shop_cart:'+(activeTenantSlug||'default'))||'[]')}catch{}
  const found=old.find(x=>x.key===line.key);
  const next=found?old.map(x=>x.key===line.key?{...x,quantity:Number(x.quantity||0)+1}:x):[...old,line];
  localStorage.setItem('menmozhi_shop_cart:'+(activeTenantSlug||'default'),JSON.stringify(next));
  if(token){
   try{await api.post('/commerce/cart/items',{product_id:item.id,quantity:1,tenant_slug:activeTenantSlug||undefined})}
   catch(error){setProductNotice(error.response?.data?.detail||'Unable to add this product to your retailer cart.');return false}
  }
  setProductNotice(`${item.name} added to your cart.`);
  setInfoProduct(null);
  return true;
 }
 async function buyProductNow(item){
  if(!item||item.in_stock===false)return;
  const added=await addProductToCart(item);
  if(added)window.location.href='/checkout?tenant='+encodeURIComponent(activeTenantSlug||'');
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
 async function backToLiveWebcam(){
  setError('');setShowCapturedPreview(false);setPollTimedOut(false);setJob(null);setResultSources({});
  const activeTracks=stream?.getVideoTracks?.().filter(track=>track.readyState==='live')||[];
  if(activeTracks.length){setCamera(true);return}
  await openCamera(target);
 }
 function retryCurrent(){setJob(null);setPollTimedOut(false);setResultSources({});setError('')}
 function openHistory(item){setJob(item);setJobStartedAt(item.created_at?new Date(item.created_at).getTime():Date.now());setPollTimedOut(false);setError('')}
 async function submit(e){e.preventDefault();setError('');
  if(currentUser?.role==='customer'&&!bodyMeasurementLoaded){setError('Checking your saved body measurements. Please try again in a moment.');return}
  if(currentUser?.role==='customer'&&!bodyMeasurements&&!bodyPromptDismissed){setBodyPromptOpen(true);return}
  const missing=views.filter(v=>!photos[v]);
  if(isSuperAdmin&&!activeTenantSlug){setError('Select a retailer workspace before starting Virtual Try-On.');return}
  if(!views.length||missing.length){setError('Please capture your photo first. Click Capture, then press TryOn Now.');return}
  if(source==='catalogue'&&!product){setSelectProductPrompt(true);return}
  setBusy(true);try{
  if(!consent?.ai_photo_processing)throw new Error('Please accept the photo-processing permission before starting Virtual Try-On.');
  const body=new FormData();
  if(source==='catalogue')body.append('product_id',product);
  if(activeTenantSlug)body.append('tenant_slug',activeTenantSlug);
  // In-store mode sends only the customer photo, which also contains the held garment.
  body.append('selected_views',JSON.stringify(views));
  views.forEach(v=>body.append('customer_images',photos[v]));
  const {data}=await api.post('/tryon/jobs',body,{headers:{'Content-Type':'multipart/form-data','Idempotency-Key':crypto.randomUUID()}});setJob(data);setJobStartedAt(Date.now());setPollTimedOut(false);setResultSources({});loadHistory(1);api.get('/tryon/me/usage').then(r=>setUsage(r.data)).catch(()=>{});
 }catch(e){
  const detail=e.response?.data?.detail;
  const message=detail?.message||detail||e.message||'Unable to start Virtual Try-On. Please try again.';
  setError(message);
  if(detail?.top_up_required===true){
   openCreditTopup(Number(detail?.required_input_images||views.length),Number(detail?.required_output_images||views.length));
  }
 }finally{setBusy(false)}}
 async function savePromptMeasurements(){setBusy(true);setError('');try{const measurements=Object.fromEntries(['height','chest_circumference','waist_circumference','hip_circumference'].filter(key=>bodyDraft[key]!==undefined&&bodyDraft[key]!=='').map(key=>[key,bodyDraft[key]]));const {data}=await api.put('/profile/body-measurements',{unit:bodyMeasurementUnit,measurements});const values=data.measurements||{};setBodyMeasurements(Object.keys(values).length?values:null);setBodyPromptDismissed(true);setBodyPromptOpen(false);if(!bodyEditOnly)setTimeout(()=>document.querySelector('.tryon-page form')?.requestSubmit(),0);setBodyEditOnly(false)}catch(e){setError(e.response?.data?.detail||'Unable to save measurements')}finally{setBusy(false)}}
 async function continueWithoutMeasurements(){setBodyPromptDismissed(true);setBodyPromptOpen(false);setTimeout(()=>document.querySelector('.tryon-page form')?.requestSubmit(),0)}

 const captured=views.length>0&&views.every(v=>photos[v]);
 const allowed=!!consent?.ai_photo_processing;
 const completed=views.filter(v=>photos[v]).length;
 const selectedProduct=products.find(p=>p.id===product);
 const availableViews=Number(usage?.available_views??(Number(usage?.remaining||0)+Number(usage?.ai_credits||0)));
 const generationBusy=!!job&&['queued','processing'].includes(job.status);

 return <main className={kioskMode?'tryon-page kiosk-tryon tryon-pro tryon-kiosk-mode':'tryon-page kiosk-tryon tryon-pro'}>{bodyPromptOpen&&<div className="tryon-modal-backdrop" role="dialog" aria-modal="true" aria-label="Add body measurements"><section className="tryon-modal-card"><button type="button" className="tryon-modal-close" onClick={()=>setBodyPromptOpen(false)} aria-label="Close">×</button><small>PRIVATE PROFILE DETAILS</small><h3>{bodyEditOnly?'Edit your body measurements':'Save your body measurements?'}</h3><p>{bodyEditOnly?'Update or clear any measurement. These details are private to your account and used only to guide Virtual Try-On.':'You have not saved your body measurements yet. Add optional measurements for future virtual try-on sessions.'}</p><label>Measurement unit</label><select className="form-select mb-2" value={bodyMeasurementUnit} onChange={e=>setBodyMeasurementUnit(e.target.value)}><option value="cm">Centimetres (cm)</option><option value="in">Inches (in)</option></select><p className="tryon-measurements-note">Optional · add only the measurements you know. You can continue without saving them.</p><div className="tryon-measurements-grid">{[['height','Height'],['chest_circumference','Chest'],['waist_circumference','Waist'],['hip_circumference','Hip']].map(([key,label])=><label key={key}>{label}<input className="form-control" type="number" min="1" max="300" step="0.1" inputMode="decimal" placeholder={bodyMeasurementUnit} value={bodyDraft[key]||''} onChange={e=>setBodyDraft(v=>({...v,[key]:e.target.value}))}/></label>)}</div><footer><button type="button" className="btn btn-outline-secondary" onClick={()=>{if(bodyEditOnly){setBodyPromptOpen(false);setBodyEditOnly(false)}else continueWithoutMeasurements()}} disabled={busy}>{bodyEditOnly?'Cancel':'Skip for now'}</button><button type="button" className="btn btn-primary" onClick={savePromptMeasurements} disabled={busy}>{busy?'Saving…':bodyEditOnly?'Save Changes':'Add Measurements'}</button></footer></section></div>}
  {isSuperAdmin&&<div className="tryon-tenant-picker tryon-tenant-picker-compact"><span>Store</span><select value={activeTenantSlug} onChange={e=>chooseTryonTenant(e.target.value)} disabled={tenantOptionsLoading||!tryonTenantOptions.length}><option value="">{tenantOptionsLoading?'Loading retailers…':'Select retailer'}</option>{tryonTenantOptions.map(t=><option key={t.id} value={t.slug}>{t.display_name||t.name}</option>)}</select></div>}
  {isSuperAdmin&&!activeTenantSlug&&<div className="tryon-tenant-empty" role="status"><b>{tenantOptionsLoading?'Loading eligible retailer workspaces…':'No retailer workspace selected'}</b><span>{tenantOptionsLoading?'Please wait while active retailers with Virtual Try-On enabled are loaded.':'Select an active retailer with Virtual Try-On enabled to load its catalogue and start a fitting.'}</span></div>}
  <button type="button" className="tryon-home-shortcut" title="Home" aria-label="Go to home page" onClick={()=>{window.location.href='/'}}><Home size={17}/></button>
  {!consentLoaded?<div className="tryon-notice">Checking your account permissions…</div>:!allowed?<section className="tryon-consent-panel"><div className="tryon-consent-symbol"><ShieldCheck size={24}/></div><div className="tryon-consent-copy"><span className="tryon-eyebrow">PHOTO PRIVACY</span><h2>Before we create your look</h2><p>Your selected images are securely sent for processing to create your virtual fitting preview. You can continue without retaining original photos on this retailer server.</p><label><input type="checkbox" checked={processingConsent} onChange={e=>setProcessingConsent(e.target.checked)}/><span><b>I agree to photo processing for Virtual Try-On <em>Required</em></b><small>I understand my photo is processed to generate the requested preview.</small></span></label><label><input type="checkbox" checked={storageConsent} onChange={e=>setStorageConsent(e.target.checked)}/><span><b>Allow retailer to retain my original photos <em>Optional</em></b><small>When unchecked, originals are removed from application storage after processing.</small></span></label><button type="button" className="tryon-consent-accept" onClick={acceptPhotoConsent} disabled={!processingConsent||guestBusy}>{guestBusy?'Saving permission…':'Accept & continue'}</button></div></section>:null}
  <div className="tryon-product-rail" aria-label="Select a catalogue product">
   <div className="tryon-product-rail-title"><b>Choose your product</b><small>{products.length} virtual try-on items</small></div>
   <div className="tryon-product-strip">{products.map(p=><article className={`tryon-product-tile ${product===p.id&&source==='catalogue'?'selected':''}`} key={p.id}>
    <button type="button" className="tryon-product-select" aria-label={`Select ${p.name}`} title={p.name} onClick={()=>{setProduct(p.id);setSource('catalogue');setProductNotice('')}}>
     <span className="tryon-product-tile-image">{p.images?.[0]?.image_url?<img src={productImageUrl(p.images[0].image_url)} alt={p.name}/>:<ImageIcon size={22}/>}</span>
     <b>{p.name}</b><small>₹{Number(p.selling_price||0).toLocaleString('en-IN')}</small>
    </button>
    <button type="button" className="tryon-product-info" onClick={()=>setInfoProduct(p)} aria-label={`Product details for ${p.name}`} title="Price, details and SKU"><Info size={15}/></button>
    {product===p.id&&source==='catalogue'&&<span className="tryon-product-selected"><CheckCircle2 size={15}/></span>}
   </article>)}</div><button type="button" className={'tryon-instore-select '+(source==='physical'?'selected':'')} onClick={()=>{setSource('physical');setProduct('')}}><Camera size={16}/> In-store garment</button>
  </div>
  <div className="tryon-pro-grid"><aside className="tryon-product-rail-side" aria-label="Catalogue product selector"><div className="tryon-product-rail-side-heading"><span className="tryon-eyebrow">CATALOGUE</span><b>Choose a product</b><small>{products.length} available items</small></div><div className="tryon-product-mini-list">{products.map(p=><button type="button" key={p.id} className={product===p.id&&source==='catalogue'?'active':''} aria-label={`Select ${p.name}`} title={p.name} onClick={()=>{setProduct(p.id);setSource('catalogue');}}><span>{p.images?.[0]?.image_url?<img src={productImageUrl(p.images[0].image_url)} alt={p.name}/>:<ImageIcon size={19}/>}</span><b>{p.name}</b><small>₹{Number(p.selling_price||0).toLocaleString('en-IN')}</small>{product===p.id&&source==='catalogue'&&<CheckCircle2 size={14}/>}</button>)}</div><button type="button" className={'tryon-instore-select '+(source==='physical'?'selected':'')} onClick={()=>{setSource('physical');setProduct('')}}><Camera size={16}/> In-store garment</button></aside><section className="tryon-pro-main"><form onSubmit={submit}>

   <div className="tryon-inline-camera">
    <div ref={cameraStage} style={cameraSize?{width:`${cameraSize.width}px`,height:`${cameraSize.height}px`}:undefined} className={`tryon-inline-camera-stage${cameraSize?' has-saved-size':''}${cameraResizeEnabled?' is-resizable':''}`}>
     <button type="button" className={`tryon-camera-resize-toggle${cameraResizeEnabled?' active':''}`} aria-label={cameraResizeEnabled?'Finish adjusting webcam size':'Adjust webcam size'} title="Adjust preview size. When enabled, drag the lower-right corner; the size is saved in this browser." aria-pressed={cameraResizeEnabled} onClick={()=>setCameraResizeEnabled(value=>!value)}><SlidersHorizontal size={16}/></button>
     <button type="button" className="tryon-camera-size-reset" title="Reset webcam size" aria-label="Reset webcam preview size" onClick={()=>{cameraResizeDrag.current=null;cameraSizeRef.current=null;try{localStorage.removeItem(CAMERA_SIZE_KEY)}catch{}setCameraResizeEnabled(false);setCameraSize(null)}}><Expand size={14}/></button>
     {cameraResizeEnabled&&<button type="button" className="tryon-camera-resize-handle" title="Drag to resize the camera preview" aria-label="Drag to resize camera preview" onPointerDown={beginCameraResize} onPointerMove={moveCameraResize} onPointerUp={finishCameraResize} onPointerCancel={finishCameraResize}><MoveDiagonal size={15}/></button>}
     <button type="button" className="tryon-camera-switch" title="Switch camera" aria-label="Switch camera" onClick={switchCamera} disabled={!stream}><SwitchCamera size={16}/></button>{bodyMeasurementLoaded&&currentUser?.role==='customer'&&<button type="button" className="tryon-measurements-overlay" onClick={()=>{setBodyDraft(bodyMeasurements||{});setBodyEditOnly(true);setBodyPromptOpen(true)}} aria-label={bodyMeasurements?'Edit body measurements':'Add body measurements'} title={bodyMeasurements?'Edit body measurements':'Add body measurements'}><Ruler size={16}/></button>}
     {captureCountdown>0&&<div className="tryon-capture-countdown" role="status" aria-live="assertive"><span>{captureCountdown}</span><small>Get ready</small></div>}
     {generationBusy?<div className="tryon-generation-stage">
      {previewUrls[target]||previewUrls.front?<img className="tryon-generation-source-image" src={previewUrls[target]||previewUrls.front} alt="Captured photo being processed for virtual try-on"/>:stream&&camera&&<video ref={node=>{video.current=node;if(node&&stream){node.srcObject=stream;node.play?.().catch(()=>{})}}} autoPlay playsInline muted/>}
      <div className="tryon-generation-effects" aria-hidden="true">
       <i className="tryon-gen-orbit orbit-a"/><i className="tryon-gen-orbit orbit-b"/><i className="tryon-gen-orbit orbit-c"/>
       <i className="tryon-gen-scan scan-a"/><i className="tryon-gen-scan scan-b"/>
       <i className="tryon-gen-star star-a">✦</i><i className="tryon-gen-star star-b">✧</i><i className="tryon-gen-star star-c">✦</i><i className="tryon-gen-star star-d">✧</i><i className="tryon-gen-star star-e">✦</i><i className="tryon-gen-dot dot-a"/><i className="tryon-gen-dot dot-b"/><i className="tryon-gen-dot dot-c"/>
      </div>
      <div className="tryon-generation-caption"><span className="tryon-generation-spinner"><Sparkles size={24}/></span><b>{job.status==='queued'?'Preparing your fitting room':'Creating your look'}</b><small>{job.provider_stage==='request_started'?'Applying the visible garment and refining fabric details':'Scanning the customer view and fitting the selected item'}</small><em>{job.provider_current_view?LABEL[job.provider_current_view]||job.provider_current_view:'Virtual Try-On in progress'}</em></div>
     </div>:job?.status==='succeeded'?Object.keys(resultSources).length>0?<div className={Object.keys(resultSources).length===1?'tryon-stage-results single':'tryon-stage-results multi'}>{Object.entries(resultSources).map(([view,url])=><article key={view}><b>{LABEL[view]||view}</b><img src={url} alt={(LABEL[view]||view)+' virtual try-on result'}/><div><a href={url} download={'menmozhi-tryon-'+view+'.png'}><Download size={13}/> Download</a><button type="button" onClick={()=>shareResult(view,url)}><Share2 size={13}/> Share</button></div></article>)}</div>:<div className="tryon-stage-loading"><RefreshCw size={28} className="spin"/><b>Loading your fitting preview…</b></div>
     :job?.status==='failed'?<div className="tryon-stage-failed"><AlertCircle size={30}/><b>We couldn't complete this fitting</b><span>{job.error||'Please retry your fitting.'}</span><button type="button" onClick={retryCurrent}>Try again</button></div>
     :showCapturedPreview&&(previewUrls[target]||previewUrls.front)?<div className="tryon-captured-preview-wrap"><img className="tryon-captured-preview" src={previewUrls[target]||previewUrls.front} alt="Captured customer photo preview"/><span className="tryon-captured-badge"><CheckCircle2 size={14}/> Photo captured</span><div className="tryon-captured-actions"><button type="button" onClick={()=>backToLiveWebcam()} aria-label="Retake photo" title="Retake photo"><RotateCcw size={17}/></button><button type="button" onClick={()=>document.querySelector('.tryon-page form')?.requestSubmit()} aria-label="Start virtual try-on" title="Start virtual try-on" disabled={!captured||busy}><Sparkles size={17}/></button></div></div>
     :stream&&camera?<div className="tryon-live-camera-wrap"><video ref={node=>{video.current=node;if(node&&stream){node.srcObject=stream;node.play?.().catch(()=>{})}}} autoPlay playsInline muted/><span className="tryon-inline-live on"><i/> LIVE CAMERA</span>{source==='physical'&&<div className="tryon-physical-camera-tip"><b>In-store garment</b><span>Hold the garment close to the area where you would wear it. Keep your face and the complete item visible in the same frame.</span></div>}</div>
     :<div className="tryon-inline-camera-placeholder"><Camera size={31}/><b>Live camera preview</b><span>{source==='physical'?'Allow camera access in your browser, then stand in frame holding the garment where it would be worn.':'Allow camera access in your browser to start the live fitting preview.'}</span></div>}
    </div>
    <div className="tryon-inline-camera-actions"><span>{previewUrls[target]?'Previewing captured photo':'Capture target'}: <b>{LABEL[target]}</b></span>{(job?.status==='succeeded'||previewUrls[target])&&<button type="button" className="tryon-back-live-btn" onClick={backToLiveWebcam} title="Use the same camera again"><Camera size={15}/> {job?.status==='succeeded'?'Capture another photo':'Retake photo'}</button>}</div>
   </div>
   <div className="tryon-pro-card"><div className="tryon-section-head"><span className="tryon-step-no">02</span><div><h2>Capture your photos</h2><p>Choose the angles you want to preview. For in-store garments, hold the item visibly in-frame for each angle.</p></div></div>
    <div className="tryon-view-options tryon-output-mode">
     <button type="button" className={outputMode==='single'?'chosen':''} onClick={()=>setViewMode('single')} aria-label="Front view only" title="Front view only"><CheckCircle2 size={16}/><span>Front</span></button>
     <button type="button" className={outputMode==='four'?'chosen':''} onClick={()=>setViewMode('four')} aria-label="Multiview" title="Multiview"><Layers size={16}/><span>Multi</span></button>
    </div>
    <p className="tryon-mode-hint">{outputMode==='single'?'One generated image using your front-facing photo. For an in-store garment, hold the item in-frame.':'Four separately generated images using your front, back, left and right photos. Hold the item in-frame for every angle.'}</p>
    <div className="tryon-capture-list">{views.map(view=><div className="tryon-capture-item" key={view}><div className="tryon-capture-thumb">{previewUrls[view]?<img src={previewUrls[view]} alt={`${LABEL[view]} original photo`}/>:<Camera size={21}/>}</div><div className="tryon-capture-meta"><b>{LABEL[view]}</b><span>{photos[view]?(photos[view].name||'Photo ready to submit'):'No photo yet'}</span></div><button type="button" className={photos[view]?'tryon-retake-btn tryon-capture-icon-btn':'tryon-capture-btn tryon-capture-icon-btn'} onClick={()=>startCaptureCountdown(view)} aria-label={photos[view]?'Retake '+LABEL[view]+' photo':'Capture '+LABEL[view]+' photo'} title={photos[view]?'Retake photo (3-second timer)':'Capture photo (3-second timer)'}><Camera size={18}/></button><button type="button" className="tryon-upload-btn tryon-upload-icon-btn" onClick={()=>uploadInputs.current[view]?.click()} aria-label={'Upload '+LABEL[view]+' photo'} title="Upload photo instead"><Upload size={17}/></button><input ref={el=>{uploadInputs.current[view]=el}} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={e=>{acceptImage(e.target.files?.[0],view);e.target.value=''}}/></div>)}</div>
    <div className="tryon-capture-progress"><div><span>{completed} of {views.length} photos captured</span><b>{views.length?Math.round(completed/views.length*100):0}%</b></div><div className="tryon-progress-track"><i style={{width:`${views.length?completed/views.length*100:0}%`}}/></div></div>
   </div>
   {error&&<div className="tryon-error d-flex align-items-center gap-2" role="alert"><AlertCircle size={18}/><span className="flex-grow-1">{String(error)}</span><button type="button" className="btn-close btn-close-white flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
   <div className="tryon-submit-dock"><button className="tryon-generate-btn tryon-submit-btn" type="submit" disabled={busy||!allowed||!consentLoaded||!usage||!!(job&&['queued','processing'].includes(job.status))}>{busy?<><RefreshCw className="spin"/> Preparing your look…</>:<><Sparkles size={19}/> TryOn Now</>}</button></div>
  </form></section>
  <aside className="tryon-pro-side">
   <div className="tryon-pro-card tryon-output-card">
    <div className="tryon-section-head compact"><span className="tryon-results-icon"><ImageIcon size={18}/></span><div><h2>Your fitting preview</h2><p>{job?.status==='succeeded'?'Your generated look is ready':'Your generated look will appear here'}</p></div></div>
    {Object.keys(resultSources).length>0?<div className={`tryon-output-grid ${Object.keys(resultSources).length===1?'single-view':'four-view'}`}>{Object.entries(resultSources).map(([view,url])=><article className="tryon-output-tile" key={view}><b>{LABEL[view]||view}</b><img src={url} alt={`${LABEL[view]||view} virtual try-on result`}/><div className="tryon-output-actions"><a href={url} download={`menmozhi-tryon-${view}.png`}><Download size={14}/> Download</a><button type="button" onClick={()=>shareResult(view,url)}><Share2 size={14}/> Share</button></div></article>)}</div>:<div className="tryon-output-empty"><ImageIcon size={30}/><b>{job?.status==='succeeded'?'Loading your result…':'Ready for your new look?'}</b><span>{job?.status==='succeeded'?'Preparing your saved preview.':'Choose a product or hold a garment in-frame, then start Try-On.'}</span></div>}
    {job?.status==='succeeded'&&Object.keys(resultSources).length>0&&<button type="button" className="tryon-output-retry" onClick={retryCurrent}><RotateCcw size={16}/> Try Again</button>}
   </div>
   <div className="tryon-pro-card tryon-side-card"><span className="tryon-side-kicker">{usage?.is_unlimited_daily?'SUPER ADMIN ALLOWANCE':usage?.is_wallet_only?'ALLOCATED AI CREDITS':'YOUR DAILY ALLOWANCE'}</span><div className="tryon-allowance"><strong>{usage?.is_unlimited_daily?'∞':usage?.is_wallet_only?Number(usage?.available_views||0).toLocaleString('en-IN'):usage?.remaining??'—'}</strong><span>{usage?.is_unlimited_daily?'wallet-funded views':usage?.is_wallet_only?'available image views':'included images left today'}</span></div><div className="tryon-progress-track"><i style={{width:`${usage?.daily_limit?Math.min(100,(usage.used/usage.daily_limit)*100):0}%`}}/></div><small>{usage?.is_unlimited_daily?'Super Admin has no daily cap; every generated view uses one allocated AI credit.':usage?.is_wallet_only?'Retailer and staff accounts use allocated AI credits for every generated view. Customer accounts receive nine included views per day.':`${usage?.used??0} of ${usage?.daily_limit??9} daily included images used`}</small><div className="tryon-wallet-credit-line"><span>{usage?.is_wallet_only?'Available AI credits':'Additional allocated credits'}</span><b>{Number(usage?.ai_credits||0).toLocaleString('en-IN')}</b></div><div className="tryon-usage-summary"><div><span>Total Try-Ons</span><b>{Number(usage?.total_tryons||0).toLocaleString('en-IN')}</b></div><div><span>Successful outputs</span><b>{Number(usage?.total_output_images||0).toLocaleString('en-IN')}</b></div></div><button type="button" className="tryon-add-credits-btn" onClick={()=>openCreditTopup()}><CreditCard size={15}/> Add AI credits / Try-On now</button></div>
   <div className="tryon-pro-card tryon-history-card"><div className="tryon-section-head compact"><span className="tryon-results-icon"><History size={18}/></span><div><h2>Generation history</h2><p>{guestMode?'Recent previews saved to this kiosk session':'Recent previews for this account'}</p></div>{isRetailAdmin&&<button type="button" className="tryon-history-refresh" onClick={()=>{setHistoryModalOpen(true);loadHistory(1)}} disabled={historyLoading} aria-label="Open full history" title="Open full history"><Expand size={15}/></button>}<button type="button" className="tryon-history-refresh" onClick={()=>loadHistory(1)} disabled={historyLoading} aria-label="Refresh history"><RefreshCw size={15}/></button></div>
    <div className="tryon-history-filters"><label>From<input type="date" value={historyFrom} max={historyTo||undefined} onChange={e=>setHistoryFrom(e.target.value)}/></label><label>To<input type="date" value={historyTo} min={historyFrom||undefined} onChange={e=>setHistoryTo(e.target.value)}/></label><button type="button" onClick={()=>loadHistory(1)} disabled={historyLoading}>Apply</button><button type="button" onClick={()=>{setHistoryFrom('');setHistoryTo('');loadHistory(1,true)}} disabled={historyLoading}>Clear</button></div>
    <div className="tryon-history-list">{historyItems.map(item=><div className="tryon-history-item" key={item.job_id}><div className="tryon-history-thumb">{historySources[item.job_id]?<img src={historySources[item.job_id]} alt="Saved try-on preview"/>:<ImageIcon size={20}/>}</div><div className="tryon-history-meta"><b>{item.product_name||'Virtual Try-On'}</b>{isRetailAdmin&&<small className="tryon-history-shopper">{item.shopper_name||'Kiosk Guest'}{item.shopper_email?' · '+item.shopper_email:''}{item.shopper_phone?' · '+item.shopper_phone:''}</small>}<span>{item.input_image_count||item.selected_views?.length||1} input · {item.output_image_count||item.selected_views?.length||1} output</span><small>{item.created_at?new Date(item.created_at).toLocaleString('en-IN'):''}</small></div><div className="tryon-history-actions"><span className={`tryon-history-status status-${item.status}`}>{item.status}</span><button type="button" className="btn btn-sm btn-outline-primary" onClick={()=>openHistory(item)}>View</button></div></div>)}
     {!historyItems.length&&<div className="text-center text-muted py-4 small">{historyLoading?'Loading history…':'No fitting previews have been generated yet.'}</div>}
    </div>
    <div className="tryon-history-pagination"><span>{historyTotal?(`${(historyPage-1)*20+1}–${Math.min(historyPage*20,historyTotal)} of ${historyTotal}`):'No records'}</span><div><button type="button" disabled={historyPage<=1||historyLoading} onClick={()=>loadHistory(historyPage-1)}>Previous</button><button type="button" disabled={historyPage*20>=historyTotal||historyLoading} onClick={()=>loadHistory(historyPage+1)}>View more</button></div></div>
   </div>
  </aside>
  {topupOpen&&<div className="tryon-product-info-backdrop tryon-credit-topup-backdrop" role="dialog" aria-modal="true" aria-label="Add Virtual Try-On image credits"><section className="tryon-credit-topup-dialog"><header><div><span className="tryon-eyebrow"><CreditCard size={14}/> SECURE IMAGE CREDIT TOP-UP</span><h2>Add AI credits / Try-On now</h2><p>Choose how many input and output images you want to add to this session/account.</p></div><button type="button" onClick={()=>setTopupOpen(false)} aria-label="Close credit top-up"><X size={20}/></button></header>
    <div className="tryon-credit-count-grid"><label>Input images<input type="number" min="1" max="500" step="1" value={topupInput} onChange={e=>{setTopupInput(e.target.value);setTopupQuote(null)}}/><small>{source==='physical'?'One customer photo with the garment held in-frame per view':'Customer photo plus catalogue product image per view'}</small></label><label>Output images<input type="number" min="1" max="500" step="1" value={topupOutput} onChange={e=>{setTopupOutput(e.target.value);setTopupQuote(null)}}/><small>Generated Try-On previews</small></label></div>
    <button type="button" className="tryon-quote-btn" onClick={quoteCreditTopup} disabled={topupBusy||!topupInput||!topupOutput}>{topupBusy?'Calculating…':'Calculate total'}</button>
    {topupQuote&&<div className="tryon-credit-quote"><div><span>Input images</span><b>{topupQuote.input_images}</b></div><div><span>Output images</span><b>{topupQuote.output_images}</b></div><div><span>Subtotal</span><b>₹{Number(topupQuote.subtotal).toFixed(2)}</b></div><div><span>GST ({topupQuote.gst_rate})</span><b>₹{Number(topupQuote.gst_amount).toFixed(2)}</b></div><div className="tryon-credit-total"><span>Total payable</span><b>₹{Number(topupQuote.total_amount).toFixed(2)}</b></div></div>}
    {topupError&&<div className="tryon-error d-flex align-items-center gap-2" role="alert"><AlertCircle size={16}/><span className="flex-grow-1">{topupError}</span><button type="button" className="btn-close btn-close-white flex-shrink-0" aria-label="Dismiss error" onClick={()=>setTopupError('')}/></div>}
    <footer><button type="button" className="tryon-secondary-btn" onClick={()=>setTopupOpen(false)} disabled={topupBusy}>Cancel</button><button type="button" className="tryon-pay-credit-btn" onClick={payCreditTopup} disabled={!topupQuote||topupBusy}><CreditCard size={17}/> {topupBusy?'Opening payment…':'Pay securely with Razorpay'}</button></footer><small className="tryon-credit-payment-note">Credits are added only after Razorpay confirms the payment as captured. Failed or abandoned payments do not add credits.</small>{guestMode&&<small className="tryon-guest-credit-note">Guest purchases stay with this kiosk browser session for up to 30 days. Do not clear browser data or end this visitor session before using the credits.</small>}
   </section></div>}
  {selectProductPrompt&&<div className="tryon-product-info-backdrop tryon-select-product-backdrop" role="dialog" aria-modal="true" aria-labelledby="tryon-select-product-title"><section className="tryon-select-product-dialog"><span className="tryon-select-product-icon"><ShoppingBag size={24}/></span><h2 id="tryon-select-product-title">Select your product to try</h2><p>Choose an item from the catalogue, or switch to In-store garment to try a physical item.</p><div><button type="button" className="tryon-select-product-cancel" onClick={()=>setSelectProductPrompt(false)}>Choose a product</button><button type="button" className="tryon-select-product-physical" onClick={()=>{setSource('physical');setProduct('');setSelectProductPrompt(false);setError('')}}><Camera size={15}/> In-store garment</button></div><button type="button" className="tryon-select-product-close" onClick={()=>setSelectProductPrompt(false)} aria-label="Close product selection prompt"><X size={17}/></button></section></div>}
  {historyModalOpen&&isRetailAdmin&&<div role="dialog" aria-modal="true" aria-label="Virtual Try-On history" style={{position:'fixed',inset:0,zIndex:10050,background:'rgba(10,20,40,.78)',display:'grid',placeItems:'center',padding:16}}><section style={{width:'min(1200px,100%)',maxHeight:'92vh',background:'#fff',borderRadius:18,display:'flex',flexDirection:'column',overflow:'hidden',color:'#172b4d'}}><header style={{padding:'18px 22px',display:'flex',justifyContent:'space-between',alignItems:'center',borderBottom:'1px solid #e7edf5'}}><div><h2 style={{margin:0,fontSize:21}}>Virtual Try-On history</h2><p style={{margin:'4px 0 0',color:'#64748b'}}>Full-size previews · {historyTotal} records</p></div><button type="button" className="btn btn-outline-secondary" onClick={()=>setHistoryModalOpen(false)}>Close</button></header><div style={{overflowY:'auto',padding:20}}><div className="tryon-history-filters"><label>From<input type="date" value={historyFrom} max={historyTo||undefined} onChange={e=>setHistoryFrom(e.target.value)}/></label><label>To<input type="date" value={historyTo} min={historyFrom||undefined} onChange={e=>setHistoryTo(e.target.value)}/></label><button type="button" onClick={()=>loadHistory(1)} disabled={historyLoading}>Apply</button><button type="button" onClick={()=>{setHistoryFrom('');setHistoryTo('');loadHistory(1,true)}} disabled={historyLoading}>Clear</button></div><div style={{display:'grid',gridTemplateColumns:'repeat(auto-fill,minmax(280px,1fr))',gap:16,marginTop:18}}>{historyItems.map(item=><article key={item.job_id} style={{border:'1px solid #e2e8f0',borderRadius:14,overflow:'hidden',background:'#fff'}}><div style={{height:320,background:'#f1f5f9',display:'grid',placeItems:'center'}}>{historySources[item.job_id]?<img src={historySources[item.job_id]} alt="Try-On result" onClick={()=>setHistoryFullImage(historySources[item.job_id])} style={{width:'100%',height:'100%',objectFit:'contain',cursor:'zoom-in'}}/>:<span className="text-muted">Preview unavailable</span>}</div><div style={{padding:14}}><b>{item.product_name||'Virtual Try-On'}</b>{currentUser?.role==='super_admin'&&item.tenant_name&&<div className="small text-primary">{item.tenant_name}</div>}<div className="small text-muted mt-1">{item.shopper_name||'Customer'}{item.shopper_email?' · '+item.shopper_email:''}</div><div className="small text-muted">{item.created_at?new Date(item.created_at).toLocaleString('en-IN'):''} · {item.status}</div><div className="d-flex gap-2 mt-2">{historySources[item.job_id]&&<><a className="btn btn-sm btn-outline-primary" href={historySources[item.job_id]} download={'tryon-'+item.job_id+'.png'}>Download</a><button className="btn btn-sm btn-outline-secondary" onClick={()=>setHistoryFullImage(historySources[item.job_id])}>Full size</button></>}</div></div></article>)}</div>{!historyItems.length&&<div className="text-center text-muted py-5">{historyLoading?'Loading history…':'No Virtual Try-On history found.'}</div>}<div className="d-flex justify-content-between align-items-center mt-3"><span className="small text-muted">{historyTotal} total records</span><div className="d-flex gap-2"><button className="btn btn-outline-secondary btn-sm" disabled={historyPage<=1||historyLoading} onClick={()=>loadHistory(historyPage-1)}>Previous</button><button className="btn btn-outline-secondary btn-sm" disabled={historyPage*20>=historyTotal||historyLoading} onClick={()=>loadHistory(historyPage+1)}>Next</button></div></div></div></section></div>}
  {historyFullImage&&<div role="dialog" aria-modal="true" aria-label="Full-size Try-On image" onClick={()=>setHistoryFullImage('')} style={{position:'fixed',inset:0,zIndex:10060,background:'rgba(0,0,0,.92)',display:'grid',placeItems:'center',padding:20,cursor:'zoom-out'}}><button type="button" className="btn btn-light" onClick={()=>setHistoryFullImage('')} style={{position:'absolute',right:20,top:20}}>Close</button><img src={historyFullImage} alt="Full-size Virtual Try-On result" style={{maxWidth:'96vw',maxHeight:'92vh',objectFit:'contain'}}/></div>}
  {productNotice.includes('added to your cart')&&<div className="tryon-cart-confirm-backdrop" role="status" aria-live="polite"><section className="tryon-cart-confirm"><CheckCircle2 size={30}/><h3>Added to cart</h3><p>{productNotice}</p><div><button type="button" onClick={()=>setProductNotice('')}>Continue Try-On</button><a href={'/shop/'+encodeURIComponent(activeTenantSlug||'')}>Back to products</a></div></section></div>}
  {infoProduct&&<div className="tryon-product-info-backdrop" role="dialog" aria-modal="true" aria-label="Catalogue product details"><section className="tryon-product-info-dialog"><header><div><span className="tryon-eyebrow">PRODUCT INFORMATION</span><h2>{infoProduct.name}</h2></div><button type="button" onClick={()=>setInfoProduct(null)} aria-label="Close product information"><X size={20}/></button></header><div className="tryon-product-info-body">{(infoProduct.images||[]).length>0&&<img src={productImageUrl(infoProduct.images[0].image_url)} alt={infoProduct.name}/>}<div><strong>₹{Number(infoProduct.selling_price||0).toLocaleString('en-IN')}</strong><p>{infoProduct.description||'No product description available.'}</p><dl><dt>SKU</dt><dd>{infoProduct.sku||'—'}</dd><dt>Brand</dt><dd>{infoProduct.brand||'—'}</dd><dt>Availability</dt><dd>{infoProduct.in_stock===false?'Out of stock':'In stock'}</dd></dl></div></div><div className="tryon-product-info-actions"><button type="button" onClick={()=>addProductToCart(infoProduct)} disabled={infoProduct.in_stock===false}><ShoppingBag size={16}/> Add to Cart</button><button type="button" onClick={()=>buyProductNow(infoProduct)} disabled={infoProduct.in_stock===false}>Buy Now →</button></div>{productNotice&&!productNotice.includes('added to your cart')&&<p className="tryon-product-notice" role="alert">{productNotice}</p>}</section></div>}
 </div></main>;
}

