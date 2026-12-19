import {useEffect,useState} from 'react';
import {api,useAuth} from './store/auth';
import {ArrowLeft,MapPin,PackageCheck,CreditCard,LoaderCircle} from 'lucide-react';
const productImage=url=>url?(url.startsWith('http')?url:new URL(url,window.location.origin).toString()):'';

let razorpayLoaderPromise=null;
function ensureRazorpayLoaded(){
 if(window.Razorpay)return Promise.resolve(true);
 if(razorpayLoaderPromise)return razorpayLoaderPromise;
 razorpayLoaderPromise=new Promise((resolve,reject)=>{
  let script=document.querySelector('script[src*="checkout.razorpay.com/v1/checkout.js"]');
  const finish=()=>{if(window.Razorpay)resolve(true);else reject(new Error('Razorpay Checkout could not be loaded. Check your internet connection, browser extensions or content blocker, then retry.'))};
  if(script&&script.dataset.loadFailed==='true'){script.remove();script=null}
  if(!script){script=document.createElement('script');script.src='https://checkout.razorpay.com/v1/checkout.js';script.async=true;script.crossOrigin='anonymous';document.head.appendChild(script)}
  if(window.Razorpay){resolve(true);return}
  script.addEventListener('load',finish,{once:true});
  script.addEventListener('error',()=>{script.dataset.loadFailed='true';reject(new Error('Unable to load Razorpay Checkout. Please allow checkout.razorpay.com and retry.'))},{once:true});
  window.setTimeout(()=>{if(!window.Razorpay)reject(new Error('Razorpay Checkout loading timed out. Please retry.'))},15000);
 }).catch(error=>{razorpayLoaderPromise=null;throw error});
 return razorpayLoaderPromise;
}


function GuestCheckout({tenantSlug,cartStorageKey}){
 const [items,setItems]=useState([]),[form,setForm]=useState({recipient_name:'',phone:'',email:'',line1:'',line2:'',city:'',state:'',pincode:'',country:'India'}),[method,setMethod]=useState('razorpay'),[config,setConfig]=useState({payment_mode:'simulation',cod_enabled:false,shipping_fee:'0',business:{display_name:'Retail Store'}}),[notes,setNotes]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[order,setOrder]=useState(null),[guestToken,setGuestToken]=useState(''),[simulation,setSimulation]=useState(false);
 useEffect(()=>{try{const raw=JSON.parse(localStorage.getItem(cartStorageKey)||'[]');setItems(Array.isArray(raw)?raw:[])}catch{setItems([])}api.get('/commerce/config',{params:{tenant_slug:tenantSlug||undefined}}).then(r=>setConfig(r.data||{})).catch(e=>setError(e.response?.data?.detail||'Unable to load store checkout settings.'))},[cartStorageKey,tenantSlug]);
 const subtotal=items.reduce((sum,x)=>sum+(Number(x.price||x.selling_price||0)*Number(x.quantity||1)),0);
 const update=(key,value)=>setForm(old=>({...old,[key]:value}));
 function updateGuestItem(item,quantity){
  const qty=Math.max(1,Math.min(50,Number(quantity)||1));
  setItems(old=>{const next=old.map(row=>(row.key||row.id||row.product_id)===(item.key||item.id||item.product_id)?{...row,quantity:qty}:row);localStorage.setItem(cartStorageKey,JSON.stringify(next));return next});
 }
 function removeGuestItem(item){
  if(!window.confirm('Remove '+(item.name||'this product')+' from your cart?'))return;
  setItems(old=>{const next=old.filter(row=>(row.key||row.id||row.product_id)!==(item.key||item.id||item.product_id));localStorage.setItem(cartStorageKey,JSON.stringify(next));return next});
 }
 async function place(){
  setError('');setMessage('');
  if(!items.length){setError('Your cart is empty.');return}
  if(Object.entries(form).some(([k,v])=>k!=='line2'&&typeof v==='string'&&v.trim()==='')||!form.email.includes('@')){setError('Enter your name, valid email, mobile number and complete delivery address.');return}
  setBusy(true);
  try{
   const idempotencyKey=sessionStorage.getItem('menmozhi_guest_checkout_idem')||crypto.randomUUID();
   const accessToken=sessionStorage.getItem('menmozhi_guest_checkout_token')|| (crypto.randomUUID()+crypto.randomUUID());
   sessionStorage.setItem('menmozhi_guest_checkout_idem',idempotencyKey);sessionStorage.setItem('menmozhi_guest_checkout_token',accessToken);
   const {data}=await api.post('/commerce/checkout',{tenant_slug:tenantSlug||undefined,items:items.map(x=>({product_id:x.id||x.product_id,variant_id:x.variant_id||null,quantity:Number(x.quantity||1)})),address:form,email:form.email,guest_access_token:accessToken,payment_method:method,notes:notes.trim()||null},{headers:{'Idempotency-Key':idempotencyKey}});
   setOrder(data);const access=data.guest_access_token||'';setGuestToken(access);
   if(access)sessionStorage.setItem('menmozhi_guest_order:'+data.id,access);sessionStorage.removeItem('menmozhi_guest_checkout_idem');sessionStorage.removeItem('menmozhi_guest_checkout_token');
   if(method==='razorpay'&&config.payment_mode==='simulation'){setSimulation(true);setMessage('Test simulation only. No money will be collected.');return}
   if(method==='razorpay'){
    await ensureRazorpayLoaded();
    if(!data.razorpay?.key_id||!data.razorpay?.order_id||!Number(data.razorpay?.amount))throw new Error('The store payment gateway did not return a valid Razorpay order. Please contact the retailer before retrying.');
    const checkout=new window.Razorpay({key:data.razorpay.key_id,amount:data.razorpay.amount,currency:data.razorpay.currency,name:config.business?.display_name||'Retail Store',description:'Order '+data.order_number,order_id:data.razorpay.order_id,handler:async response=>{try{const verified=await api.post('/commerce/guest/payments/verify',{order_id:data.id,guest_access_token:access,razorpay_payment_id:response.razorpay_payment_id,razorpay_signature:response.razorpay_signature});setOrder(verified.data.order);setMessage('Payment verified. Your order is confirmed.');localStorage.removeItem(cartStorageKey);window.location.assign('/')}catch(e){setError(e.response?.data?.detail||'Payment verification is pending. Keep your secure order access details.')}},modal:{ondismiss:()=>{api.post('/commerce/guest/payments/abandoned',{order_id:data.id,guest_access_token:access}).catch(()=>{});setMessage('Payment window closed. Your order remains pending payment.')}},theme:{color:'#2456a6'}});checkout.open();
   }else{localStorage.removeItem(cartStorageKey);setMessage('Order placed. Payment is due on delivery.')}
  }catch(e){setError(e.response?.data?.detail||e.message||'Unable to place order.')}finally{setBusy(false)}
 }
 async function simulate(outcome){setBusy(true);try{const r=await api.post('/commerce/guest/payments/simulate',{order_id:order.id,guest_access_token:guestToken,outcome});setOrder(r.data.order);setSimulation(false);setMessage(r.data.message);if(outcome==='success'){localStorage.removeItem(cartStorageKey);window.location.assign('/')}}catch(e){setError(e.response?.data?.detail||'Payment simulation failed.')}finally{setBusy(false)}}
 const fields=[['recipient_name','Full name'],['email','Email address'],['phone','Mobile number'],['line1','Address line 1'],['line2','Address line 2 (optional)'],['city','City'],['state','State'],['pincode','PIN code'],['country','Country']];
 return <main className="container py-4" style={{maxWidth:1000}}><a href={tenantSlug?'/shop/'+encodeURIComponent(tenantSlug):'/shop'} onClick={e=>{e.preventDefault();window.location.assign('/shop?refresh='+Date.now())}} className="btn btn-link px-0"><ArrowLeft size={16}/> Back to shopping</a><h1 className="fw-bold mb-3">Guest checkout</h1><p className="text-muted">No account is required. Enter your contact and delivery details to complete your purchase.</p>{error&&<div className="alert alert-danger">{error}</div>}{message&&<div className="alert alert-info">{message}</div>}
 {order?<section className="card border-0 shadow-sm p-4"><PackageCheck size={42} className="text-success"/><h3 className="mt-2">Order {order.order_number}</h3><p>Status: <b>{order.status}</b> · Payment: <b>{order.payment_status}</b></p><h4>₹{order.total}</h4>{simulation&&<div className="d-flex gap-2"><button className="btn btn-success" disabled={busy} onClick={()=>simulate('success')}>Simulate success</button><button className="btn btn-outline-danger" disabled={busy} onClick={()=>simulate('failure')}>Simulate failure</button></div>}<p className="small text-muted mt-3">Your secure order access is saved in this browser session. Do not share your access token.</p><a className="btn btn-outline-primary mt-2" href={'/guest/order/'+encodeURIComponent(order.id)}>Track this order</a><button className="btn btn-primary mt-2 ms-2" onClick={()=>location.href='/' }>Continue shopping</button></section>:<div className="row g-4"><section className="col-lg-7"><div className="card border-0 shadow-sm p-4"><h5><MapPin size={18}/> Contact & delivery address</h5><div className="row g-2 mt-1">{fields.map(([key,label])=><div className={key==='line1'||key==='line2'?'col-12':'col-md-6'} key={key}><label className="form-label">{label}</label><input className="form-control" value={form[key]} required={key!=='line2'} type={key==='email'?'email':'text'} onChange={e=>update(key,e.target.value)}/></div>)}</div></div><div className="card border-0 shadow-sm p-4 mt-3"><h5><CreditCard size={18}/> Payment method</h5><label className="d-block border rounded p-3"><input type="radio" checked={method==='razorpay'} onChange={()=>setMethod('razorpay')}/> {config.payment_mode==='simulation'?'Test payment (no real charge)':'Online payment'}</label><label className="d-block border rounded p-3 mt-2"><input type="radio" checked={method==='cod'} disabled={!config.cod_enabled} onChange={()=>setMethod('cod')}/> Cash on Delivery {!config.cod_enabled&&'(Unavailable)'}</label><textarea className="form-control mt-3" rows="2" value={notes} onChange={e=>setNotes(e.target.value)} placeholder="Delivery instructions (optional)"/></div></section><aside className="col-lg-5"><div className="card border-0 shadow-sm p-4"><h5>Order summary</h5>{items.map((x,i)=><div className="border-bottom py-2" key={x.key||x.id||x.product_id||i}><div className="d-flex justify-content-between gap-2"><span>{x.name||'Product'}</span><b>₹{(Number(x.price||x.selling_price||0)*Number(x.quantity||1)).toFixed(2)}</b></div><div className="d-flex align-items-center gap-2 mt-2"><small>Qty</small><button type="button" className="btn btn-sm btn-outline-secondary" disabled={Number(x.quantity)<=1} onClick={()=>updateGuestItem(x,Number(x.quantity)-1)}>−</button><b>{x.quantity||1}</b><button type="button" className="btn btn-sm btn-outline-secondary" disabled={Number(x.quantity)>=50} onClick={()=>updateGuestItem(x,Number(x.quantity)+1)}>+</button><button type="button" className="btn btn-sm btn-outline-primary" onClick={()=>{const next=prompt('Enter quantity (1–50)',String(x.quantity||1));if(next!==null&&/^\d+$/.test(next)&&Number(next)>=1&&Number(next)<=50)updateGuestItem(x,Number(next));else if(next!==null)setError('Enter a whole-number quantity between 1 and 50.')}}>Edit</button><button type="button" className="btn btn-sm btn-outline-danger" onClick={()=>removeGuestItem(x)}>Remove</button></div></div>)}<div className="d-flex justify-content-between mt-3"><b>Subtotal</b><b>₹{subtotal.toFixed(2)}</b></div><div className="d-flex justify-content-between mt-2"><span>Store shipping fee</span><span>₹{Number(config.shipping_fee||0).toFixed(2)}</span></div><div className="d-flex justify-content-between"><span>Product delivery fees</span><span>₹{items.reduce((sum,x)=>sum+Number(x.delivery_fee??x.attributes?.delivery_fee??0)*Number(x.quantity||1),0).toFixed(2)}</span></div><div className="alert alert-info small mt-3 mb-2">The seller may charge a delivery fee additionally. If any delivery fee applies, we will inform you before it is collected. You can place your order even when no delivery fee has been added.</div><small className="text-muted">Final tax, delivery charges and stock are recalculated securely by the store server.</small><button className="btn btn-primary btn-lg w-100 mt-4" disabled={busy||!items.length} onClick={place}>{busy?<><LoaderCircle className="spin"/> Processing…</>:'Place order'}</button></div></aside></div>}</main>
}

export default function Checkout(){
 const token=useAuth(s=>s.token);
 const tenantSlug=new URLSearchParams(window.location.search).get('tenant')||'';
 const cartStorageKey='menmozhi_shop_cart:'+(tenantSlug||'default');
 return token?<AuthenticatedCheckout/>:<GuestCheckout tenantSlug={tenantSlug} cartStorageKey={cartStorageKey}/>;
}

function AuthenticatedCheckout(){
 const tenantSlug=new URLSearchParams(window.location.search).get('tenant')||'';
 const cartStorageKey='menmozhi_shop_cart:'+(tenantSlug||'default');
 const [cart,setCart]=useState({items:[],subtotal:'0'}),[previewImage,setPreviewImage]=useState(null),[addresses,setAddresses]=useState([]),[address,setAddress]=useState(''),[method,setMethod]=useState('razorpay'),[form,setForm]=useState({label:'Home',recipient_name:'',phone:'',line1:'',line2:'',city:'',state:'',pincode:'',country:'India',is_default:true}),[adding,setAdding]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[order,setOrder]=useState(null),[codEnabled,setCodEnabled]=useState(false),[shippingFee,setShippingFee]=useState('0'),[paymentMode,setPaymentMode]=useState('simulation'),[storeName,setStoreName]=useState('Retail Store'),[simulationPending,setSimulationPending]=useState(false),[notes,setNotes]=useState(''),[loadFailed,setLoadFailed]=useState(false),[buyerGstRequested,setBuyerGstRequested]=useState(false),[buyerGstin,setBuyerGstin]=useState(''),[buyerGstName,setBuyerGstName]=useState('');
 async function load(){
  const results=await Promise.allSettled([
   api.get('/commerce/cart',{params:{tenant_slug:tenantSlug||undefined}}),
   api.get('/commerce/addresses'),
   api.get('/commerce/config',{params:{tenant_slug:tenantSlug||undefined}})
  ]);
  const failures=[];
  if(results[0].status==='fulfilled'){
   setCart(results[0].value.data);
  }else{
   const failure=results[0].reason;const data=failure?.response?.data||{};
   failures.push('Cart: '+(data.detail||failure.message||'Unable to load')+(data.request_id?' (Reference '+data.request_id+')':''));
  }
  if(results[1].status==='fulfilled'){
   const rows=results[1].value.data||[];setAddresses(rows);
   if(!address&&rows.length)setAddress(rows.find(x=>x.is_default)?.id||rows[0].id);
  }else{
   const failure=results[1].reason;const data=failure?.response?.data||{};
   failures.push('Delivery addresses: '+(data.detail||failure.message||'Unable to load')+(data.request_id?' (Reference '+data.request_id+')':''));
  }
  if(results[2].status==='fulfilled'){
   const cfg=results[2].value.data||{};setCodEnabled(!!cfg.cod_enabled);setShippingFee(cfg.shipping_fee||'0');
   setPaymentMode(cfg.payment_mode||'simulation');setStoreName(cfg.business?.display_name||'Retail Store');
  }else{
   const failure=results[2].reason;const data=failure?.response?.data||{};
   failures.push('Payment settings: '+(data.detail||failure.message||'Unable to load')+(data.request_id?' (Reference '+data.request_id+')':''));
  }
  setLoadFailed(failures.length>0);
  setError(failures.length?'Checkout could not load all required data. '+failures.join(' · '):'');
 }
 useEffect(()=>{(async()=>{try{await load();let saved=[];try{saved=JSON.parse(localStorage.getItem(cartStorageKey)||'[]')}catch{}if(Array.isArray(saved)&&saved.length){await syncGuestCart();}}catch(e){setError(e.response?.data?.detail||e.message||'Unable to load checkout')}})()},[tenantSlug,cartStorageKey]);
 const codAvailable=codEnabled&&cart.items.length>0&&cart.items.every(x=>x.cod_enabled!==false);
 useEffect(()=>{if(method==='cod'&&!codAvailable)setMethod('razorpay')},[method,codAvailable]);
 async function addAddress(e){e.preventDefault();setError('');try{const {data}=await api.post('/commerce/addresses',form);await load();setAddress(data.id);setAdding(false)}catch(e){setError(e.response?.data?.detail||'Unable to save address')}}
 async function syncGuestCart(){
  let raw=[];
  try{raw=JSON.parse(localStorage.getItem(cartStorageKey)||'[]')}catch{throw new Error('Your saved shopping cart could not be read. Please return to the store and add the products again.')}
  if(!Array.isArray(raw)||!raw.length)return;
  const {data:serverCart}=await api.get('/commerce/cart',{params:{tenant_slug:tenantSlug||undefined}});
  const existing=serverCart.items||[];
  for(const item of raw){
   const productId=item.product_id||item.id;
   const quantity=Math.max(1,Math.min(50,Number(item.quantity)||1));
   if(!productId)throw new Error('A cart product is missing its product ID. Please return to the retailer store and add it again.');
   const match=existing.find(row=>row.product_id===productId&&(row.variant_id||null)===(item.variant_id||null));
   if(match){
    if(Number(match.quantity)!==quantity)await api.patch('/commerce/cart/items/'+match.id,{quantity},{params:{tenant_slug:tenantSlug||undefined}});
   }else{
    await api.post('/commerce/cart/items',{product_id:productId,variant_id:item.variant_id||null,quantity,tenant_slug:tenantSlug||undefined});
   }
  }
  localStorage.removeItem(cartStorageKey);
  await load();
 }
 async function updateCartItem(item,quantity){
  const qty=Math.max(1,Math.min(50,Number(quantity)||1));
  setBusy(true);setError('');try{
   const {data}=await api.patch('/commerce/cart/items/'+item.id,{quantity:qty},{params:{tenant_slug:tenantSlug||undefined}});
   setCart(data);setNotice('Cart quantity updated.');
  }catch(e){setError(e.response?.data?.detail||'Unable to update this cart item.')}finally{setBusy(false)}
 }
 async function removeCartItem(item){
  if(!window.confirm('Remove '+(item.name||'this product')+' from your cart?'))return;
  setBusy(true);setError('');try{
   const {data}=await api.delete('/commerce/cart/items/'+item.id,{params:{tenant_slug:tenantSlug||undefined}});
   setCart(data);setNotice('Product removed from your cart.');
  }catch(e){setError(e.response?.data?.detail||'Unable to remove this product.')}finally{setBusy(false)}
 }
 async function placeOrder(){setError('');if(buyerGstRequested){const gstin=buyerGstin.trim().toUpperCase();if(!/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$/.test(gstin)) {setError('Enter a valid 15-character GSTIN or turn off GST invoice details.');return}if(!buyerGstName.trim()){setError('Enter the registered GST billing name.');return}}setBusy(true);try{if(!address)throw new Error('Please add or select a delivery address');if(!cart.items.length){await syncGuestCart();const refreshed=await api.get('/commerce/cart',{params:{tenant_slug:tenantSlug||undefined}});if(!refreshed.data.items?.length)throw new Error('Your cart is empty for this retailer store. Return to the store, add the product again and retry.');setCart(refreshed.data);}else localStorage.removeItem(cartStorageKey);const {data}=await api.post('/commerce/checkout',{tenant_slug:tenantSlug||undefined,address_id:address,payment_method:method,notes:notes.trim()||null,buyer_gst_requested:buyerGstRequested,buyer_gstin:buyerGstRequested?buyerGstin.trim().toUpperCase():null,buyer_gst_name:buyerGstRequested?buyerGstName.trim():null},{headers:{'Idempotency-Key':crypto.randomUUID()}});setOrder(data);if(method==='razorpay'&&paymentMode==='simulation'){setSimulationPending(true);setNotice('Simulation mode: no money will be collected. Choose a simulated outcome below.');return}
 if(method==='razorpay'){
  await ensureRazorpayLoaded();
  if(!data.razorpay?.key_id||!data.razorpay?.order_id||!Number(data.razorpay?.amount))throw new Error('The store payment gateway did not return a valid Razorpay order. Please contact the retailer before retrying.');
  const checkout=new window.Razorpay({key:data.razorpay.key_id,amount:data.razorpay.amount,currency:data.razorpay.currency,name:storeName,description:`Order ${data.order_number}`,order_id:data.razorpay.order_id,handler:async response=>{try{const verified=await api.post('/commerce/payments/verify',{order_id:data.id,razorpay_payment_id:response.razorpay_payment_id,razorpay_signature:response.razorpay_signature});setOrder(verified.data.order);setNotice('Payment verified. Your order is confirmed.');window.location.assign('/')}catch(e){setError(e.response?.data?.detail||'Payment verification is pending. Please check your orders.')}},modal:{ondismiss:()=>{api.post('/commerce/payments/abandoned',{order_id:data.id}).catch(()=>{});setNotice('Payment window closed. Your order remains pending payment.')}},theme:{color:'#2456a6'}});checkout.open();
 }else{setNotice('Order placed successfully. Payment is due on delivery.');await load()}
 }catch(e){setError(e.response?.data?.detail||e.message||'Unable to place order')}finally{setBusy(false)}}
 const update=(k,v)=>setForm(old=>({...old,[k]:v}));
 const stockPools=cart.items.reduce((groups,item)=>{
  const key=item.stock_pool_key||(item.product_id+':'+(item.variant_id||'base'));
  const pool=groups[key]||(groups[key]={quantity:0,stock:Number(item.stock)||0});
  pool.quantity+=Number(item.quantity)||0;
  pool.stock=Math.min(pool.stock,Number(item.stock)||0);
  return groups;
 },{});
 const stockPoolFor=item=>stockPools[item.stock_pool_key||(item.product_id+':'+(item.variant_id||'base'))]||{quantity:Number(item.quantity)||0,stock:Number(item.stock)||0};
 const lineHasStock=item=>stockPoolFor(item).quantity<=stockPoolFor(item).stock;
 const cartHasStockIssue=Object.values(stockPools).some(pool=>pool.quantity>pool.stock);
 const displayedSubtotal=Number(cart.subtotal||0)>0?Number(cart.subtotal):cart.items.reduce((sum,item)=>sum+Number(item.unit_price||item.price||item.selling_price||0)*Number(item.quantity||0),0);
 const productDeliveryTotal=cart.items.reduce((sum,item)=>sum+Number(item.delivery_fee??item.attributes?.delivery_fee??0)*Number(item.quantity||0),0);
 if(order&&order.status==='confirmed')return <main className="container py-5"><div className="card p-5 text-center shadow-sm"><PackageCheck size={52} className="text-success mx-auto"/><h1 className="mt-3">Order confirmed</h1><p>{notice||'Your order has been placed.'}</p><h4>{order.order_number}</h4><p>Total: ₹{order.total}</p><p>Payment status: <b>{order.payment_status}</b></p><button className="btn btn-primary" onClick={()=>location.href=(tenantSlug?'/shop/'+encodeURIComponent(tenantSlug):'/shop')}>Continue shopping</button></div></main>;
 return <main className="container py-4" style={{maxWidth:1050}}><button className="btn btn-link px-0" onClick={()=>location.href='/' }><ArrowLeft size={16}/> Back to store home</button><h1 className="fw-bold mb-4">Checkout</h1>{error&&<div className="alert alert-danger d-flex align-items-center justify-content-between gap-2" role="alert"><span>{String(error)}</span><div className="d-flex align-items-center gap-2"><button type="button" className="btn btn-sm btn-outline-danger" onClick={()=>load()}>Retry</button><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div></div>}{notice&&<div className="alert alert-info">{notice}</div>}<div className="row g-4"><section className="col-lg-7"><div className="card border-0 shadow-sm p-4 mb-4"><h5><MapPin size={18}/> Delivery address</h5>{addresses.map(a=><label key={a.id} className="d-flex gap-2 border rounded p-3 my-2"><input type="radio" checked={address===a.id} onChange={()=>setAddress(a.id)}/><span><b>{a.recipient_name} · {a.label}</b><br/><small>{a.line1}{a.line2?`, ${a.line2}`:''}, {a.city}, {a.state} - {a.pincode}<br/>{a.phone}</small></span></label>)}<button className="btn btn-outline-primary mt-2" onClick={()=>setAdding(v=>!v)}>+ Add new address</button>{adding&&<form className="row g-2 mt-2" onSubmit={addAddress}>{[['recipient_name','Full name'],['phone','Phone'],['line1','Address line 1'],['line2','Address line 2'],['city','City'],['state','State'],['pincode','PIN code']].map(([k,l])=><div className="col-md-6" key={k}><input className="form-control" placeholder={l} value={form[k]} required={k!=='line2'} onChange={e=>update(k,e.target.value)}/></div>)}<div><button className="btn btn-primary">Save address</button></div></form>}</div><div className="card border-0 shadow-sm p-4"><h5><CreditCard size={18}/> Payment method</h5><label className="d-block border rounded p-3 my-2"><input type="radio" checked={method==='razorpay'} onChange={()=>{setMethod('razorpay');setSimulationPending(false)}}/> {paymentMode==='simulation'?'Simulated payment (no real charge)':paymentMode==='razorpay_test'?'Razorpay · Test mode':'Razorpay · Live payment'}</label><div className="small text-muted">Configured payment mode: <b>{paymentMode==='razorpay_live'?'LIVE':paymentMode==='razorpay_test'?'TEST':'SIMULATION'}</b></div>{simulationPending&&<div className="border rounded p-3 mt-3 bg-light"><b>Payment simulation</b><p className="small text-muted mb-2">This is a test only. No customer funds are transferred.</p><div className="d-flex flex-wrap gap-2"><button className="btn btn-success" onClick={async()=>{setBusy(true);try{const r=await api.post('/commerce/payments/simulate',{order_id:order.id,outcome:'success'});setOrder(r.data.order);setNotice(r.data.message);setSimulationPending(false);window.location.assign('/')}catch(e){setError(e.response?.data?.detail||'Simulation failed')}finally{setBusy(false)}}} disabled={busy}>Simulate success</button><button className="btn btn-outline-danger" onClick={async()=>{setBusy(true);try{const r=await api.post('/commerce/payments/simulate',{order_id:order.id,outcome:'failure'});setOrder(r.data.order);setNotice(r.data.message);setSimulationPending(false)}catch(e){setError(e.response?.data?.detail||'Simulation failed')}finally{setBusy(false)}}} disabled={busy}>Simulate failure</button></div></div>}<label className={`d-block border rounded p-3 my-2 ${codAvailable?'':'opacity-75'}`}><input type="radio" checked={method==='cod'} disabled={!codAvailable} onChange={()=>setMethod('cod')}/> Cash on Delivery {codAvailable?'':'(Unavailable)'}{!codEnabled&&<small className="d-block text-muted mt-1">Enable COD in Storefront Settings → Checkout & delivery.</small>}{codEnabled&&cart.items.some(x=>x.cod_enabled===false)&&<small className="d-block text-muted mt-1">COD is disabled for one or more products in this cart.</small>}</label></div></section><aside className="col-lg-5"><div className="card border-0 shadow-sm p-4"><h5>Order summary</h5>{cart.items.map(x=><div key={x.id} className="checkout-summary-item"><button type="button" className="checkout-summary-photo" onClick={()=>setPreviewImage({src:productImage(x.image_url||x.image),name:x.name})} aria-label={`View full image of ${x.name}`} title="View product image">{x.image_url||x.image?<img src={productImage(x.image_url||x.image)} alt={x.name} style={{width:"100%",height:"100%",objectFit:"contain",objectPosition:"center"}}/>:<div className="checkout-summary-photo-empty"><PackageCheck size={20}/></div>}</button><div className="checkout-summary-description"><b>{x.name}</b>{(x.variant_attributes?.color||x.variant_attributes?.color_label)&&<small className="d-block text-muted">Colour: {x.variant_attributes.color||x.variant_attributes.color_label}</small>}{(x.variant_attributes?.size||x.variant_attributes?.size_label)&&<small className="d-block text-muted">Size: {x.variant_attributes.size||x.variant_attributes.size_label}</small>}{!(x.variant_attributes?.color||x.variant_attributes?.color_label||x.variant_attributes?.size||x.variant_attributes?.size_label)&&x.variant_name&&<small className="d-block text-muted">{x.variant_name}</small>}<div className="d-flex align-items-center flex-wrap gap-2 mt-2"><span className="small">Qty</span><button type="button" className="btn btn-sm btn-outline-secondary" disabled={busy||Number(x.quantity)<=1} onClick={()=>updateCartItem(x,Number(x.quantity)-1)} aria-label={`Decrease quantity of ${x.name}`}>−</button><b>{x.quantity}</b><button type="button" className="btn btn-sm btn-outline-secondary" disabled={busy||Number(x.quantity)>=50||Number(x.quantity)>=Number(x.stock)} onClick={()=>updateCartItem(x,Number(x.quantity)+1)} aria-label={`Increase quantity of ${x.name}`}>+</button><button type="button" className="btn btn-sm btn-outline-primary" disabled={busy} onClick={()=>{const next=prompt('Enter quantity (1–50)',String(x.quantity));if(next!==null&&/^\d+$/.test(next)&&Number(next)>=1&&Number(next)<=50)updateCartItem(x,Number(next));else if(next!==null)setError('Enter a whole-number quantity between 1 and 50.')}}>Edit</button><button type="button" className="btn btn-sm btn-outline-danger" disabled={busy} onClick={()=>removeCartItem(x)}>Remove</button></div><small className={lineHasStock(x)?'text-success':'text-danger'}>{lineHasStock(x)?stockPoolFor(x).stock+' available'+(x.stock_pool_shared?' across all sizes / colours':''):'Only '+stockPoolFor(x).stock+' available across selected options · '+stockPoolFor(x).quantity+' selected'}</small></div><b className="checkout-summary-line-total">₹{(Number(x.price)*x.quantity).toFixed(2)}</b></div>)}<section className="checkout-buyer-gst mt-3 border rounded p-3">
 <label className="d-flex align-items-center gap-2 mb-0">
  <input type="checkbox" checked={buyerGstRequested} onChange={event=>setBuyerGstRequested(event.target.checked)}/>
  <span><b>Need a GST invoice?</b><small className="d-block text-muted">Optional</small></span>
 </label>
 {buyerGstRequested&&<div className="row g-2 mt-2">
  <div className="col-md-6"><input className="form-control" aria-label="Buyer GSTIN" placeholder="GSTIN (15 characters)" maxLength={15} value={buyerGstin} onChange={event=>setBuyerGstin(event.target.value.toUpperCase())} required/></div>
  <div className="col-md-6"><input className="form-control" aria-label="GST registered billing name" placeholder="Registered billing name" maxLength={160} value={buyerGstName} onChange={event=>setBuyerGstName(event.target.value)} required/></div>
 </div>}
</section>
<div className="checkout-customer-notes mt-3"><textarea className="form-control" rows="3" maxLength={1000} value={notes} onChange={event=>setNotes(event.target.value)} aria-label="Instructions for the retailer" placeholder="Additional instructions for the retailer (optional) — delivery preferences, product notes, or anything we should know."/><small className="text-muted">{notes.length}/1000 characters</small></div><div className="d-flex justify-content-between mt-3"><span>Subtotal</span><b>₹{displayedSubtotal.toFixed(2)}</b></div><div className="d-flex justify-content-between mt-2"><span>Store shipping fee</span><b>₹{Number(shippingFee||0).toFixed(2)}</b></div><div className="d-flex justify-content-between"><span>Product delivery fees</span><b>₹{productDeliveryTotal.toFixed(2)}</b></div><div className="alert alert-info small mt-3 mb-2">The seller may charge a delivery fee additionally. If any delivery fee applies, we will inform you before it is collected. You can place your order even when no delivery fee has been added.</div><small className="text-muted">Final tax and delivery charges are recalculated securely by the store server.</small><button className="btn btn-primary btn-lg w-100 mt-4" disabled={busy||loadFailed||(!cart.items.length&&!localStorage.getItem(cartStorageKey))||cartHasStockIssue} onClick={placeOrder}>{busy?<><LoaderCircle className="spin"/> Processing…</>:'Place order'}</button></div></aside></div>{previewImage&&<div className="checkout-image-backdrop" role="dialog" aria-modal="true" aria-label="Product image" onClick={()=>setPreviewImage(null)}><section className="checkout-image-dialog" onClick={event=>event.stopPropagation()}><button type="button" className="checkout-image-close" onClick={()=>setPreviewImage(null)} aria-label="Close image">×</button><img src={previewImage.src} alt={previewImage.name}/><b>{previewImage.name}</b></section></div>}</main>
}
