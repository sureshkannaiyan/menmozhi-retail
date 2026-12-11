import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {ArrowLeft,MapPin,PackageCheck,CreditCard,LoaderCircle} from 'lucide-react';
const productImage=url=>url?(url.startsWith('http')?url:new URL(url,window.location.origin).toString()):'';

export default function Checkout(){
 const tenantSlug=new URLSearchParams(window.location.search).get('tenant')||'';
 const cartStorageKey='menmozhi_shop_cart:'+(tenantSlug||'default');
 const [cart,setCart]=useState({items:[],subtotal:'0'}),[addresses,setAddresses]=useState([]),[address,setAddress]=useState(''),[method,setMethod]=useState('razorpay'),[form,setForm]=useState({label:'Home',recipient_name:'',phone:'',line1:'',line2:'',city:'',state:'',pincode:'',country:'India',is_default:true}),[adding,setAdding]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[order,setOrder]=useState(null),[codEnabled,setCodEnabled]=useState(false),[paymentMode,setPaymentMode]=useState('simulation'),[storeName,setStoreName]=useState('Retail Store'),[simulationPending,setSimulationPending]=useState(false),[notes,setNotes]=useState(''),[loadFailed,setLoadFailed]=useState(false),[buyerGstRequested,setBuyerGstRequested]=useState(false),[buyerGstin,setBuyerGstin]=useState(''),[buyerGstName,setBuyerGstName]=useState('');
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
   const cfg=results[2].value.data||{};setCodEnabled(!!cfg.cod_enabled);
   setPaymentMode(cfg.payment_mode||'simulation');setStoreName(cfg.business?.display_name||'Retail Store');
  }else{
   const failure=results[2].reason;const data=failure?.response?.data||{};
   failures.push('Payment settings: '+(data.detail||failure.message||'Unable to load')+(data.request_id?' (Reference '+data.request_id+')':''));
  }
  setLoadFailed(failures.length>0);
  setError(failures.length?'Checkout could not load all required data. '+failures.join(' · '):'');
 }
 useEffect(()=>{load().catch(e=>setError(e.response?.data?.detail||'Unable to load checkout'))},[tenantSlug]);
 const codAvailable=codEnabled&&cart.items.length>0&&cart.items.every(x=>x.cod_enabled!==false);
 useEffect(()=>{if(method==='cod'&&!codAvailable)setMethod('razorpay')},[method,codAvailable]);
 async function addAddress(e){e.preventDefault();setError('');try{const {data}=await api.post('/commerce/addresses',form);await load();setAddress(data.id);setAdding(false)}catch(e){setError(e.response?.data?.detail||'Unable to save address')}}
 async function syncGuestCart(){const raw=JSON.parse(localStorage.getItem(cartStorageKey)||'[]');for(const item of raw){await api.post('/commerce/cart/items',{product_id:item.id,variant_id:item.variant_id||null,quantity:item.quantity,tenant_slug:tenantSlug})}localStorage.removeItem(cartStorageKey);await load()}
 async function placeOrder(){setError('');if(buyerGstRequested){const gstin=buyerGstin.trim().toUpperCase();if(!/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$/.test(gstin)) {setError('Enter a valid 15-character GSTIN or turn off GST invoice details.');return}if(!buyerGstName.trim()){setError('Enter the registered GST billing name.');return}}setBusy(true);try{if(!address)throw new Error('Please add or select a delivery address');if(!cart.items.length)await syncGuestCart();else localStorage.removeItem(cartStorageKey);const {data}=await api.post('/commerce/checkout',{tenant_slug:tenantSlug||undefined,address_id:address,payment_method:method,notes:notes.trim()||null,buyer_gst_requested:buyerGstRequested,buyer_gstin:buyerGstRequested?buyerGstin.trim().toUpperCase():null,buyer_gst_name:buyerGstRequested?buyerGstName.trim():null},{headers:{'Idempotency-Key':crypto.randomUUID()}});setOrder(data);if(method==='razorpay'&&paymentMode==='simulation'){setSimulationPending(true);setNotice('Simulation mode: no money will be collected. Choose a simulated outcome below.');return}
 if(method==='razorpay'){
  if(!window.Razorpay)throw new Error('Razorpay Checkout is not loaded. Refresh and try again.');
  const checkout=new window.Razorpay({key:data.razorpay.key_id,amount:data.razorpay.amount,currency:data.razorpay.currency,name:storeName,description:`Order ${data.order_number}`,order_id:data.razorpay.order_id,handler:async response=>{try{const verified=await api.post('/commerce/payments/verify',{order_id:data.id,razorpay_payment_id:response.razorpay_payment_id,razorpay_signature:response.razorpay_signature});setOrder(verified.data.order);setNotice('Payment verified. Your order is confirmed.')}catch(e){setError(e.response?.data?.detail||'Payment verification is pending. Please check your orders.')}},modal:{ondismiss:()=>{api.post('/commerce/payments/abandoned',{order_id:data.id}).catch(()=>{});setNotice('Payment window closed. Your order remains pending payment.')}},theme:{color:'#2456a6'}});checkout.open();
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
 if(order&&order.status==='confirmed')return <main className="container py-5"><div className="card p-5 text-center shadow-sm"><PackageCheck size={52} className="text-success mx-auto"/><h1 className="mt-3">Order confirmed</h1><p>{notice||'Your order has been placed.'}</p><h4>{order.order_number}</h4><p>Total: ₹{order.total}</p><p>Payment status: <b>{order.payment_status}</b></p><button className="btn btn-primary" onClick={()=>location.href=(tenantSlug?'/shop/'+encodeURIComponent(tenantSlug):'/shop')}>Continue shopping</button></div></main>;
 return <main className="container py-4" style={{maxWidth:1050}}><button className="btn btn-link px-0" onClick={()=>location.href='/shop'}><ArrowLeft size={16}/> Back to shopping</button><h1 className="fw-bold mb-4">Checkout</h1>{error&&<div className="alert alert-danger d-flex align-items-center justify-content-between gap-2" role="alert"><span>{String(error)}</span><div className="d-flex align-items-center gap-2"><button type="button" className="btn btn-sm btn-outline-danger" onClick={()=>load()}>Retry</button><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div></div>}{notice&&<div className="alert alert-info">{notice}</div>}<div className="row g-4"><section className="col-lg-7"><div className="card border-0 shadow-sm p-4 mb-4"><h5><MapPin size={18}/> Delivery address</h5>{addresses.map(a=><label key={a.id} className="d-flex gap-2 border rounded p-3 my-2"><input type="radio" checked={address===a.id} onChange={()=>setAddress(a.id)}/><span><b>{a.recipient_name} · {a.label}</b><br/><small>{a.line1}{a.line2?`, ${a.line2}`:''}, {a.city}, {a.state} - {a.pincode}<br/>{a.phone}</small></span></label>)}<button className="btn btn-outline-primary mt-2" onClick={()=>setAdding(v=>!v)}>+ Add new address</button>{adding&&<form className="row g-2 mt-2" onSubmit={addAddress}>{[['recipient_name','Full name'],['phone','Phone'],['line1','Address line 1'],['line2','Address line 2'],['city','City'],['state','State'],['pincode','PIN code']].map(([k,l])=><div className="col-md-6" key={k}><input className="form-control" placeholder={l} value={form[k]} required={k!=='line2'} onChange={e=>update(k,e.target.value)}/></div>)}<div><button className="btn btn-primary">Save address</button></div></form>}</div><div className="card border-0 shadow-sm p-4"><h5><CreditCard size={18}/> Payment method</h5><label className="d-block border rounded p-3 my-2"><input type="radio" checked={method==='razorpay'} onChange={()=>{setMethod('razorpay');setSimulationPending(false)}}/> {paymentMode==='simulation'?'Simulated payment (no real charge)':paymentMode==='razorpay_test'?'Razorpay · Test mode':'Razorpay · Live payment'}</label><div className="small text-muted">Configured payment mode: <b>{paymentMode==='razorpay_live'?'LIVE':paymentMode==='razorpay_test'?'TEST':'SIMULATION'}</b></div>{simulationPending&&<div className="border rounded p-3 mt-3 bg-light"><b>Payment simulation</b><p className="small text-muted mb-2">This is a test only. No customer funds are transferred.</p><div className="d-flex flex-wrap gap-2"><button className="btn btn-success" onClick={async()=>{setBusy(true);try{const r=await api.post('/commerce/payments/simulate',{order_id:order.id,outcome:'success'});setOrder(r.data.order);setNotice(r.data.message);setSimulationPending(false)}catch(e){setError(e.response?.data?.detail||'Simulation failed')}finally{setBusy(false)}}} disabled={busy}>Simulate success</button><button className="btn btn-outline-danger" onClick={async()=>{setBusy(true);try{const r=await api.post('/commerce/payments/simulate',{order_id:order.id,outcome:'failure'});setOrder(r.data.order);setNotice(r.data.message);setSimulationPending(false)}catch(e){setError(e.response?.data?.detail||'Simulation failed')}finally{setBusy(false)}}} disabled={busy}>Simulate failure</button></div></div>}<label className={`d-block border rounded p-3 my-2 ${codAvailable?'':'opacity-75'}`}><input type="radio" checked={method==='cod'} disabled={!codAvailable} onChange={()=>setMethod('cod')}/> Cash on Delivery {codAvailable?'':'(Unavailable)'}{!codEnabled&&<small className="d-block text-muted mt-1">Enable COD in Storefront Settings → Checkout & delivery.</small>}{codEnabled&&cart.items.some(x=>x.cod_enabled===false)&&<small className="d-block text-muted mt-1">COD is disabled for one or more products in this cart.</small>}</label></div></section><aside className="col-lg-5"><div className="card border-0 shadow-sm p-4"><h5>Order summary</h5>{cart.items.map(x=><div key={x.id} className="checkout-summary-item"><div className="checkout-summary-photo">{x.image?<img src={productImage(x.image)} alt={x.name}/>:<div className="checkout-summary-photo-empty"><PackageCheck size={20}/></div>}</div><div className="checkout-summary-description"><b>{x.name}</b>{(x.variant_attributes?.color||x.variant_attributes?.color_label)&&<small className="d-block text-muted">Colour: {x.variant_attributes.color||x.variant_attributes.color_label}</small>}{(x.variant_attributes?.size||x.variant_attributes?.size_label)&&<small className="d-block text-muted">Size: {x.variant_attributes.size||x.variant_attributes.size_label}</small>}{!(x.variant_attributes?.color||x.variant_attributes?.color_label||x.variant_attributes?.size||x.variant_attributes?.size_label)&&x.variant_name&&<small className="d-block text-muted">{x.variant_name}</small>}<span>Quantity: {x.quantity}</span><small className={lineHasStock(x)?'text-success':'text-danger'}>{lineHasStock(x)?stockPoolFor(x).stock+' available'+(x.stock_pool_shared?' across all sizes / colours':''):'Only '+stockPoolFor(x).stock+' available across selected options · '+stockPoolFor(x).quantity+' selected'}</small></div><b className="checkout-summary-line-total">₹{(Number(x.price)*x.quantity).toFixed(2)}</b></div>)}<section className="checkout-buyer-gst mt-3 border rounded p-3">
 <label className="d-flex align-items-center gap-2 mb-0">
  <input type="checkbox" checked={buyerGstRequested} onChange={event=>setBuyerGstRequested(event.target.checked)}/>
  <span><b>Need a GST invoice?</b><small className="d-block text-muted">Optional</small></span>
 </label>
 {buyerGstRequested&&<div className="row g-2 mt-2">
  <div className="col-md-6"><input className="form-control" aria-label="Buyer GSTIN" placeholder="GSTIN (15 characters)" maxLength={15} value={buyerGstin} onChange={event=>setBuyerGstin(event.target.value.toUpperCase())} required/></div>
  <div className="col-md-6"><input className="form-control" aria-label="GST registered billing name" placeholder="Registered billing name" maxLength={160} value={buyerGstName} onChange={event=>setBuyerGstName(event.target.value)} required/></div>
 </div>}
</section>
<div className="checkout-customer-notes mt-3"><textarea className="form-control" rows="3" maxLength={1000} value={notes} onChange={event=>setNotes(event.target.value)} aria-label="Instructions for the retailer" placeholder="Additional instructions for the retailer (optional) — delivery preferences, product notes, or anything we should know."/><small className="text-muted">{notes.length}/1000 characters</small></div><div className="d-flex justify-content-between mt-3"><span>Subtotal</span><b>₹{cart.subtotal}</b></div><small className="text-muted">Tax and shipping are calculated and confirmed by the server at checkout.</small><button className="btn btn-primary btn-lg w-100 mt-4" disabled={busy||loadFailed||(!cart.items.length&&!localStorage.getItem(cartStorageKey))||cartHasStockIssue} onClick={placeOrder}>{busy?<><LoaderCircle className="spin"/> Processing…</>:'Place order'}</button></div></aside></div></main>
}
