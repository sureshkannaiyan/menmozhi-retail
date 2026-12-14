import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {ArrowLeft,PackageCheck,RefreshCw} from 'lucide-react';

export default function GuestOrderTracking({orderId}){
 const [order,setOrder]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 async function load(){
  const token=sessionStorage.getItem('menmozhi_guest_order:'+orderId);
  if(!token){setError('Secure order access is not available in this browser session. Use the original checkout browser and session.');return}
  setBusy(true);setError('');
  try{const {data}=await api.get('/commerce/guest/orders/'+encodeURIComponent(orderId),{headers:{'X-Guest-Access-Token':token}});setOrder(data)}
  catch(e){setError(e.response?.data?.detail||'Unable to load this order.')}
  finally{setBusy(false)}
 }
 useEffect(()=>{load()},[orderId]);
 return <main className="container py-5" style={{maxWidth:760}}>
  <a href="/shop" className="btn btn-link px-0"><ArrowLeft size={16}/> Back to marketplace</a>
  <section className="card border-0 shadow-sm p-4 mt-2">
   <PackageCheck size={42} className="text-primary"/>
   <h1 className="h3 mt-2">Guest order tracking</h1>
   {error&&<div className="alert alert-warning mt-3">{error}</div>}
   {order&&<><h4 className="mt-3">{order.order_number}</h4><p className="mb-1">Order status: <b>{order.status}</b></p><p>Payment status: <b>{order.payment_status}</b></p><div className="border rounded p-3"><b>Delivery address</b><p className="mb-0">{order.address?.recipient_name}<br/>{order.address?.line1} {order.address?.line2}<br/>{order.address?.city}, {order.address?.state} - {order.address?.pincode}<br/>{order.address?.phone}</p></div><h4 className="mt-3">Total: ₹{order.total}</h4><h6>Items</h6>{order.items?.map((item,i)=><div className="d-flex justify-content-between border-bottom py-2" key={i}><span>{item.name} × {item.quantity}</span><b>₹{item.line_total}</b></div>)}</>}
   <button className="btn btn-outline-primary mt-3" disabled={busy} onClick={load}><RefreshCw size={15}/> {busy?'Refreshing…':'Refresh order status'}</button>
  </section>
 </main>
}
