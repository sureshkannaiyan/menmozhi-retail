import {useEffect,useState} from 'react';
import {api,useAuth} from './store/auth';
import {RefreshCw,FileSpreadsheet,Clock3,Info,CheckCircle2,Download,Eye} from 'lucide-react';
import Pagination from './Pagination';

const FULFILMENT_STATUSES=[
 'processing','packed','ready_for_pickup','shipped','in_transit',
 'delivered','collected','cancelled','returned'
];
const label=value=>String(value||'').replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase());

export default function OrdersWorkspace({canManage:canManageProp}){
 const {user}=useAuth();
 const canManage=canManageProp??['admin','super_admin'].includes(user?.role);
 const [orders,setOrders]=useState([]);
 const [status,setStatus]=useState('');
 const [paymentStatus,setPaymentStatus]=useState('');
 const [paymentMethod,setPaymentMethod]=useState('');
 const [dateFrom,setDateFrom]=useState('');
 const [dateTo,setDateTo]=useState('');
 const [search,setSearch]=useState('');
 const [busy,setBusy]=useState(false);
 const [notice,setNotice]=useState('');
 const [noticeType,setNoticeType]=useState('success');
 const [dialog,setDialog]=useState(null);
 const [detailOrder,setDetailOrder]=useState(null);
 const [paymentNote,setPaymentNote]=useState('');
 const [paymentReference,setPaymentReference]=useState('');
 const [refundAmount,setRefundAmount]=useState('');
 const [refundReason,setRefundReason]=useState('');
 const [refundMethod,setRefundMethod]=useState('manual');
 const [refundReference,setRefundReference]=useState('');
 const [actionBusy,setActionBusy]=useState(false);
 const [page,setPage]=useState(1);
 const [pageSize,setPageSize]=useState(20);
 const [total,setTotal]=useState(0);
 const [historyOrder,setHistoryOrder]=useState(null);
 const [historyEvents,setHistoryEvents]=useState([]);
 const [exportBusy,setExportBusy]=useState(false);

 const filterParams=()=>({
  status:status||undefined,
  payment_status:paymentStatus||undefined,
  payment_method:paymentMethod||undefined,
  date_from:dateFrom||undefined,
  date_to:dateTo||undefined,
  search:search.trim()||undefined
 });
 function notify(message,type='success'){
  setNotice(message);setNoticeType(type);
 }
 async function load(){
  setBusy(true);
  try{
   const {data}=await api.get('/commerce/admin/orders',{params:{...filterParams(),page,page_size:pageSize}});
   setOrders(data.items||[]);setTotal(data.total||0);
  }catch(error){
   notify(error.response?.data?.detail||'Unable to load orders.','danger');
  }finally{setBusy(false)}
 }
 useEffect(()=>{setPage(1)},[status,paymentStatus,paymentMethod,dateFrom,dateTo,search,pageSize]);
 useEffect(()=>{load()},[status,paymentStatus,paymentMethod,dateFrom,dateTo,search,page,pageSize]);
 useEffect(()=>{
  if(!notice)return;
  const timer=window.setTimeout(()=>setNotice(''),5000);
  return()=>window.clearTimeout(timer);
 },[notice]);

 async function exportOrders(){
  setExportBusy(true);
  try{
   const response=await api.get('/commerce/admin/orders/export',{params:filterParams(),responseType:'blob'});
   const url=URL.createObjectURL(response.data);
   const anchor=document.createElement('a');
   anchor.href=url;
   anchor.download='retail-orders-'+new Date().toISOString().slice(0,10)+'.xlsx';
   document.body.appendChild(anchor);anchor.click();anchor.remove();
   URL.revokeObjectURL(url);
   notify('Excel order report downloaded.');
  }catch(error){notify(error.response?.data?.detail||'Unable to export the filtered orders.','danger')}
  finally{setExportBusy(false)}
 }
 async function update(id,next){
  setActionBusy(true);
  try{
   const {data}=await api.patch('/commerce/admin/orders/'+id,{status:next});
   setOrders(rows=>rows.map(row=>row.id===id?{...row,...data}:row));
   notify('Fulfilment status updated.');
   await load();
  }catch(error){notify(error.response?.data?.detail||'Unable to update fulfilment status.','danger')}
  finally{setActionBusy(false)}
 }
 function markPaid(order){
  setPaymentNote('');setPaymentReference('');
  setDialog({type:'payment',order});
 }
 async function showHistory(order){
  try{
   const {data}=await api.get('/commerce/admin/orders/'+order.id+'/history');
   setHistoryOrder(order);setHistoryEvents(data.events||[]);
  }catch(error){notify(error.response?.data?.detail||'Unable to load order history.','danger')}
 }
 async function refund(order){
  setRefundAmount(String(Math.max(0,Number(order.total||0)-Number(order.refund_total||0)).toFixed(2)));
  setRefundReason('');
  setRefundMethod(order.payment_method==='razorpay'?'gateway':'manual');
  setRefundReference('');
  setDialog({type:'refund',order});
 }
 async function submitRefund(e){
  e.preventDefault();if(!dialog)return;
  const amount=Number(refundAmount);
  if(!Number.isFinite(amount)||amount<=0||amount>Number(dialog.order.total)){
   notify('Enter a valid refund amount within the order total.','danger');return;
  }
  if(!refundReason.trim()){notify('Please enter a refund reason.','danger');return}
  if(refundMethod==='manual'&&!refundReference.trim()){notify('Enter the bank/UPI transfer reference after completing the refund.','danger');return}
  setActionBusy(true);
  try{
   await api.post('/commerce/admin/orders/'+dialog.order.id+'/refund',{
    amount,reason:refundReason.trim(),refund_method:refundMethod,
    reference:refundReference.trim()||undefined
   });
   setDialog(null);notify('Refund request submitted.');
   await load();
  }catch(error){notify(error.response?.data?.detail||'Unable to submit the refund.','danger')}
  finally{setActionBusy(false)}
 }
 async function submitPayment(e){
  e.preventDefault();if(!dialog)return;
  setActionBusy(true);
  try{
   const {data}=await api.patch('/commerce/admin/orders/'+dialog.order.id+'/payment',{
    payment_status:'paid',note:paymentNote.trim()||undefined,reference:paymentReference.trim()||undefined
   });
   setOrders(rows=>rows.map(row=>row.id===dialog.order.id?{...row,...data}:row));
   setDialog(null);
   notify(dialog.order.payment_method==='cod'?'Collection confirmed. Payment marked paid.':'Payment confirmed and marked paid.');
   await load();
  }catch(error){
   notify(error.response?.data?.detail||'Unable to confirm payment collection.','danger');
  }finally{setActionBusy(false)}
 }

 return <div className="panel-card orders-management">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div><h5>Customer orders</h5><p>Track payment, fulfilment and staff activity.</p></div>
   <div className="d-flex flex-wrap gap-2">
    <button className="btn btn-outline-success" type="button" onClick={exportOrders} disabled={exportBusy}>
     {exportBusy?<RefreshCw size={15} className="spin"/>:<FileSpreadsheet size={15}/>} {exportBusy?'Preparing…':'Export Excel'}
    </button>
    <button className="btn btn-outline-primary" type="button" onClick={load} disabled={busy}><RefreshCw size={15}/></button>
   </div>
  </div>
  {notice&&<div className={'alert alert-'+noticeType+' d-flex align-items-center gap-2'} role="status"><CheckCircle2 size={16}/><span>{notice}</span></div>}
  <div className="orders-filter-grid">
   <input className="form-control" placeholder="Search order, customer or email" value={search} onChange={e=>setSearch(e.target.value)}/>
   <select className="form-select" value={status} onChange={e=>setStatus(e.target.value)}>
    <option value="">All fulfilment statuses</option>
    {['pending_payment','payment_failed',...FULFILMENT_STATUSES,'refunded'].map(value=><option key={value} value={value}>{label(value)}</option>)}
   </select>
   <select className="form-select" value={paymentStatus} onChange={e=>setPaymentStatus(e.target.value)}>
    <option value="">All payment statuses</option>
    {['pending','paid','failed','partially_refunded','refunded'].map(value=><option key={value} value={value}>{label(value)}</option>)}
   </select>
   <select className="form-select" value={paymentMethod} onChange={e=>setPaymentMethod(e.target.value)}>
    <option value="">All payment methods</option><option value="cod">Cash on Delivery</option><option value="razorpay">Razorpay</option>
   </select>
   <label><span>From</span><input className="form-control" type="date" value={dateFrom} max={dateTo||undefined} onChange={e=>setDateFrom(e.target.value)}/></label>
   <label><span>To</span><input className="form-control" type="date" value={dateTo} min={dateFrom||undefined} onChange={e=>setDateTo(e.target.value)}/></label>
  </div>
  <div className="table-responsive">
   <table className="table align-middle orders-data-table">
    <thead><tr><th>Order</th><th>Customer</th><th>Total</th><th>Payment</th><th>Fulfilment</th><th>Actions</th></tr></thead>
    <tbody>
     {orders.map(order=><tr key={order.id}>
      <td><b>{order.order_number}</b><small className="d-block text-muted">{new Date(order.created_at).toLocaleString('en-IN')}</small>{order.notes&&<small className="d-block mt-1 text-primary">Instructions: {order.notes}</small>}{order.buyer_gst_requested&&<small className="d-block text-muted">Buyer GSTIN: {order.buyer_gstin}</small>}{Number(order.refund_total||0)>0&&<small className="d-block text-danger">Refunded: ₹{order.refund_total}</small>}</td>
      <td>{order.address?.recipient_name||'—'}<small className="d-block text-muted">{order.address?.phone||''}</small></td>
      <td>₹{order.total}</td>
      <td><span className="badge text-bg-light">{label(order.payment_status)}</span><small className="d-block">{label(order.payment_method)}</small>{['cancelled','returned'].includes(order.status)&&['paid','partially_refunded'].includes(order.payment_status)&&<small className="d-block text-danger fw-semibold">Refund due · ₹{Math.max(0,Number(order.total||0)-Number(order.refund_total||0)).toFixed(2)}</small>}</td>
      <td><select className="form-select form-select-sm orders-status-select" value={order.status} onChange={e=>update(order.id,e.target.value)} disabled={!canManage||actionBusy||!FULFILMENT_STATUSES.includes(order.status)&&order.status!=='pending_payment'}>
       <option value={order.status}>{label(order.status)}</option>
       {FULFILMENT_STATUSES.filter(value=>value!==order.status).map(value=><option key={value} value={value}>{label(value)}</option>)}
      </select></td>
      <td><div className="d-flex flex-wrap gap-1">
       {canManage&&order.payment_method==='cod'&&order.payment_status==='pending'&&<button className="btn btn-sm btn-outline-success" onClick={()=>markPaid(order)}>Confirm collection</button>}
       {canManage&&['paid','partially_refunded'].includes(order.payment_status)&&<button className="btn btn-sm btn-outline-danger" onClick={()=>refund(order)}>Refund</button>}
       <button className="btn btn-sm btn-outline-primary" onClick={()=>setDetailOrder(order)} title="View order details"><Eye size={14}/><span className="ms-1">Details</span></button>
       <button className="btn btn-sm btn-outline-primary" onClick={()=>showHistory(order)} title="View order history"><Clock3 size={14}/></button>
      </div></td>
     </tr>)}
     {!orders.length&&<tr><td colSpan="6" className="text-center text-muted py-4">{busy?'Loading orders…':'No orders match these filters.'}</td></tr>}
    </tbody>
   </table>
  </div>
  <Pagination page={page} pageSize={pageSize} total={total} onPageChange={setPage} onPageSizeChange={value=>{setPageSize(value);setPage(1)}} label="orders"/>
  {detailOrder&&<div className="mm-modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)setDetailOrder(null)}}>
   <section className="mm-modal orders-detail-modal" role="dialog" aria-modal="true" aria-labelledby="order-detail-title">
    <div className="mm-modal-head"><div><span className="mm-modal-kicker">ORDER DETAILS</span><h5 id="order-detail-title">{detailOrder.order_number}</h5><p>{new Date(detailOrder.created_at).toLocaleString('en-IN')}</p></div><button type="button" className="mm-modal-close" onClick={()=>setDetailOrder(null)}>×</button></div>
    <div className="d-flex flex-wrap gap-2 mb-3">
     <span className="badge text-bg-light">Fulfilment: {label(detailOrder.status)}</span>
     <span className="badge text-bg-light">Payment: {label(detailOrder.payment_status)}</span>
     <span className="badge text-bg-light">Method: {label(detailOrder.payment_method)}</span>
    </div>
    <section className="mb-3">
     <h6>Products ordered</h6>
     <div className="table-responsive"><table className="table table-sm align-middle">
      <thead><tr><th>Product</th><th>SKU</th><th className="text-end">Qty</th><th className="text-end">Unit price</th><th className="text-end">Tax</th><th className="text-end">Line total</th></tr></thead>
      <tbody>{(detailOrder.items||[]).map((item,index)=><tr key={item.product_id+'-'+index}><td><b>{item.name}</b></td><td>{item.sku||'—'}</td><td className="text-end">{item.quantity}</td><td className="text-end">₹{item.unit_price}</td><td className="text-end">₹{item.tax_amount}</td><td className="text-end">₹{item.line_total}</td></tr>)}
       {!(detailOrder.items||[]).length&&<tr><td colSpan="6" className="text-muted text-center">No item details available.</td></tr>}
      </tbody>
     </table></div>
    </section>
    <div className="row g-3">
     <div className="col-md-7"><div className="rounded border p-3 h-100"><h6>Delivery details</h6><b>{detailOrder.address?.recipient_name||'—'}</b><div>{detailOrder.address?.phone||''}</div><div>{[detailOrder.address?.line1,detailOrder.address?.line2,detailOrder.address?.city,detailOrder.address?.state,detailOrder.address?.pincode,detailOrder.address?.country].filter(Boolean).join(', ')||'—'}</div>{(detailOrder.fulfilment_branches||[]).length>0&&<small className="d-block mt-2 text-muted">Fulfilment branch: {detailOrder.fulfilment_branches.join(', ')}</small>}</div></div>
     <div className="col-md-5"><div className="rounded border p-3 h-100"><h6>Order summary</h6>
      <div className="d-flex justify-content-between"><span>Subtotal</span><span>₹{detailOrder.subtotal}</span></div>
      <div className="d-flex justify-content-between"><span>Discount</span><span>₹{detailOrder.discount}</span></div>
      <div className="d-flex justify-content-between"><span>Tax</span><span>₹{detailOrder.tax_amount}</span></div>
      <div className="d-flex justify-content-between"><span>Shipping</span><span>₹{detailOrder.shipping_amount}</span></div>
      <hr className="my-2"/><div className="d-flex justify-content-between fw-bold"><span>Total</span><span>₹{detailOrder.total}</span></div>
     </div></div>
    </div>
    <div className="rounded border p-3 mt-3"><h6>Invoice and instructions</h6>
     {detailOrder.buyer_gst_requested?<div>GST billing name: <b>{detailOrder.buyer_gst_name||'—'}</b><br/>Buyer GSTIN: <b>{detailOrder.buyer_gstin||'—'}</b></div>:<div className="text-muted">Buyer did not request a GST invoice.</div>}
     {detailOrder.notes&&<div className="mt-2">Customer instructions: {detailOrder.notes}</div>}
    </div>
    <div className="mm-modal-actions"><button className="btn btn-light" onClick={()=>setDetailOrder(null)}>Close</button></div>
   </section>
  </div>}
  {historyOrder&&<div className="mm-modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)setHistoryOrder(null)}}>
   <section className="mm-modal orders-history-modal" role="dialog" aria-modal="true">
    <div className="mm-modal-head"><div><span className="mm-modal-kicker">ORDER AUDIT TRAIL</span><h5>Order activity</h5><p>{historyOrder.order_number} · {historyOrder.address?.recipient_name}</p></div><button type="button" className="mm-modal-close" onClick={()=>setHistoryOrder(null)}>×</button></div>
    <div className="orders-audit-list">
     {historyEvents.map(event=><article className="orders-audit-event" key={event.id}>
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2"><b>{label(event.status)}</b><time>{new Date(event.created_at).toLocaleString('en-IN',{dateStyle:'medium',timeStyle:'medium'})}</time></div>
      <p>{event.note}</p>
      <small>Updated by <b>{event.actor_name||'System'}</b>{event.actor_email?' · '+event.actor_email:''}</small>
     </article>)}
     {!historyEvents.length&&<p className="text-muted">No order activity has been recorded.</p>}
    </div>
    {(historyOrder.refunds||[]).length>0&&<section className="orders-refund-history mt-3"><h6>Refund history</h6>{historyOrder.refunds.map(refund=><article className="orders-audit-event" key={refund.id}><div className="d-flex justify-content-between gap-2"><b>₹{refund.amount} · {label(refund.status)}</b><time>{new Date(refund.processed_at||refund.created_at).toLocaleString('en-IN')}</time></div><p>{refund.reason} · {label(refund.method)}{refund.reference?' · '+refund.reference:''}{refund.gateway_refund_id?' · '+refund.gateway_refund_id:''}</p><small>Updated by <b>{refund.actor_name||'System'}</b>{refund.actor_email?' · '+refund.actor_email:''}</small></article>)}</section>}
    <div className="mm-modal-actions"><button className="btn btn-light" onClick={()=>setHistoryOrder(null)}>Close</button></div>
   </section>
  </div>}
  {dialog?.type==='refund'&&<div className="mm-modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget&&!actionBusy)setDialog(null)}}>
   <section className="mm-modal" role="dialog" aria-modal="true" aria-labelledby="order-refund-title">
    <div className="mm-modal-head"><div><span className="mm-modal-kicker">PAYMENT REFUND</span><h5 id="order-refund-title">Issue customer refund</h5><p>{dialog.order.order_number}</p></div><button type="button" className="mm-modal-close" onClick={()=>setDialog(null)} disabled={actionBusy}>×</button></div>
    <form onSubmit={submitRefund}>
     <label className="form-label">Refund amount (₹)</label>
     <input className="form-control mb-3" type="number" min="0.01" max={Math.max(0,Number(dialog.order.total||0)-Number(dialog.order.refund_total||0))} step="0.01" value={refundAmount} onChange={e=>setRefundAmount(e.target.value)} required/>
     <label className="form-label">Refund method</label>
     <select className="form-select mb-3" value={refundMethod} onChange={e=>setRefundMethod(e.target.value)}>
      <option value="manual">Manual bank / UPI transfer</option>
      {dialog.order.payment_method==='razorpay'&&<option value="gateway">Razorpay gateway refund</option>}
     </select>
     {refundMethod==='manual'&&<><label className="form-label">Bank / UPI reference</label><input className="form-control mb-3" maxLength={120} placeholder="Enter transfer reference" value={refundReference} onChange={e=>setRefundReference(e.target.value)} required/></>}
     <label className="form-label">Reason for refund</label>
     <textarea className="form-control" rows="3" maxLength="500" value={refundReason} onChange={e=>setRefundReason(e.target.value)} placeholder="Explain why this refund is being issued" required/>
     <div className="mm-modal-actions"><button type="button" className="btn btn-light" onClick={()=>setDialog(null)} disabled={actionBusy}>Cancel</button><button type="submit" className="btn btn-primary" disabled={actionBusy}>{actionBusy?'Submitting…':'Submit refund'}</button></div>
    </form>
   </section>
  </div>}
  {dialog?.type==='payment'&&<div className="mm-modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget&&!actionBusy)setDialog(null)}}>
   <section className="mm-modal" role="dialog" aria-modal="true" aria-labelledby="order-payment-title">
    <div className="mm-modal-head"><div><span className="mm-modal-kicker">PAYMENT CONFIRMATION</span><h5 id="order-payment-title">Confirm collection</h5><p>{dialog.order.order_number}</p></div><button type="button" className="mm-modal-close" onClick={()=>setDialog(null)} disabled={actionBusy}>×</button></div>
    <form onSubmit={submitPayment}>
     <div className="mm-confirm-box">Confirm that you received <b>₹{dialog.order.total}</b> from the customer. The order will be marked paid and the action will be logged.</div>
     <label className="form-label mt-3">Payment reference (optional)</label>
     <input className="form-control mb-3" maxLength={120} placeholder="Receipt or transaction reference" value={paymentReference} onChange={e=>setPaymentReference(e.target.value)}/>
     <label className="form-label">Note (optional)</label>
     <textarea className="form-control" rows="2" maxLength={500} placeholder="Add a short note" value={paymentNote} onChange={e=>setPaymentNote(e.target.value)}/>
     <div className="mm-modal-actions"><button type="button" className="btn btn-light" onClick={()=>setDialog(null)} disabled={actionBusy}>Cancel</button><button type="submit" className="btn btn-primary" disabled={actionBusy}>{actionBusy?'Saving…':'Confirm Collection'}</button></div>
    </form>
   </section>
  </div>}
 </div>;
}
