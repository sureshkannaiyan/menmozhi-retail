import {useEffect,useState} from 'react';
import {Bell,CheckCheck,ShoppingBag} from 'lucide-react';
import {api} from './store/auth';
export default function NotificationCenter({onOpenOrders}){
 const [open,setOpen]=useState(false),[items,setItems]=useState([]),[unread,setUnread]=useState(0),[error,setError]=useState('');
 async function load(){try{const {data}=await api.get('/commerce/admin/notifications',{params:{limit:30}});setItems(data.items||[]);setUnread(data.unread_count||0);setError('')}catch(e){setError(e.response?.data?.detail||'Unable to load notifications')}}
 useEffect(()=>{load();const timer=setInterval(()=>{if(document.visibilityState==='visible')load()},60000);const onVisibility=()=>{if(document.visibilityState==='visible')load()};document.addEventListener('visibilitychange',onVisibility);return()=>{clearInterval(timer);document.removeEventListener('visibilitychange',onVisibility)}},[]);
 useEffect(()=>{if(open)load()},[open]);
 async function markRead(n){try{await api.patch(`/commerce/admin/notifications/${n.id}/read`);await load();setOpen(false);onOpenOrders?.()}catch(e){setError(e.response?.data?.detail||'Unable to update notification')}}
 async function readAll(){try{await api.post('/commerce/admin/notifications/read-all');await load()}catch(e){setError('Unable to mark notifications read')}}
 return <div className="notification-center"><button className="icon-btn notification-trigger" aria-label={`Notifications, ${unread} unread`} onClick={()=>setOpen(v=>!v)}><Bell size={18}/>{unread>0&&<span className="notification-count">{unread>99?'99+':unread}</span>}</button>
 {open&&<><button className="notification-dismiss" aria-label="Close notifications" onClick={()=>setOpen(false)}></button><section className="notification-popover"><header><div><b>Notifications</b><small>{unread} unread</small></div><button className="btn btn-sm btn-link" onClick={readAll}><CheckCheck size={15}/> Mark all read</button></header>{error&&<div className="alert alert-warning m-2">{error}</div>}<div className="notification-list">{items.map(n=><button key={n.id} className={`notification-item ${n.is_read?'':'unread'}`} onClick={()=>markRead(n)}><span className="notification-icon"><ShoppingBag size={17}/></span><span className="notification-copy"><b>{n.title}</b><small>{n.message}</small><small>{new Date(n.created_at).toLocaleString('en-IN')} · Email: {n.email_status} · WhatsApp: {n.whatsapp_status}</small></span></button>)}{!items.length&&<p className="text-muted text-center p-3 mb-0">No notifications yet.</p>}</div></section></>}</div>
}
