import {useCallback,useEffect,useState} from 'react';
import {api} from './store/auth';
import {RefreshCw,ShoppingBag,ArrowRight} from 'lucide-react';

const pretty=value=>String(value||'—').replaceAll('_',' ').replace(/\\b\\w/g,c=>c.toUpperCase());
const money=value=>new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2}).format(Number(value||0));

export default function DashboardOrders({onViewAll}){
 const [orders,setOrders]=useState([]);
 const [total,setTotal]=useState(0);
 const [loading,setLoading]=useState(true);
 const [error,setError]=useState('');

 const load=useCallback(async()=>{
  setLoading(true);setError('');
  try{
   const {data}=await api.get('/commerce/admin/orders',{params:{page:1,page_size:5}});
   setOrders(Array.isArray(data.items)?data.items:[]);
   setTotal(Number(data.total||0));
  }catch(e){
   setError(e.response?.data?.detail||`Unable to load customer orders (HTTP ${e.response?.status||'network error'}).`);
  }finally{setLoading(false)}
 },[]);

 useEffect(()=>{load()},[load]);

 return <section className="panel-card mt-3 dashboard-orders">
  <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
   <div>
    <h5 className="mb-1"><ShoppingBag size={18} className="me-2"/>Recent customer orders</h5>
    <p className="text-muted small mb-0">{total} order{total===1?'':'s'} in your retailer workspace</p>
   </div>
   <div className="d-flex gap-2">
    <button type="button" className="btn btn-outline-secondary btn-sm" onClick={load} disabled={loading} aria-label="Refresh customer orders"><RefreshCw size={14} className={loading?'spin':''}/></button>
    <button type="button" className="btn btn-outline-primary btn-sm" onClick={onViewAll}>View all orders <ArrowRight size={14}/></button>
   </div>
  </div>
  {error&&<div className="alert alert-warning py-2 d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn btn-sm btn-outline-secondary" onClick={load}>Retry</button></div>}
  <div className="table-responsive">
   <table className="table align-middle mb-0">
    <thead><tr><th>Order</th><th>Customer</th><th>Payment</th><th>Fulfilment</th><th className="text-end">Total</th></tr></thead>
    <tbody>
     {orders.map(order=><tr key={order.id}>
      <td><b>{order.order_number}</b><small className="d-block text-muted">{order.created_at?new Date(order.created_at).toLocaleString('en-IN'):'—'}</small></td>
      <td>{order.address?.recipient_name||'Customer'}<small className="d-block text-muted">{order.address?.phone||''}</small></td>
      <td><span className="badge text-bg-light">{pretty(order.payment_status)}</span><small className="d-block text-muted">{pretty(order.payment_method)}</small></td>
      <td>{pretty(order.status)}</td>
      <td className="text-end fw-semibold">{money(order.total)}</td>
     </tr>)}
     {!orders.length&&<tr><td colSpan="5" className="text-center text-muted py-4">{loading?'Loading customer orders…':error?'Orders could not be loaded.':'No customer orders found for this retailer yet.'}</td></tr>}
    </tbody>
   </table>
  </div>
 </section>;
}
