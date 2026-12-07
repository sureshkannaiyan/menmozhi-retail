import {useEffect,useState} from 'react';
import {Bell,CheckCheck,ShoppingBag} from 'lucide-react';
import {api,useAuth} from './store/auth';
export default function NotificationCenter({onOpenOrders}){
 const [open,setOpen]=useState(false),[items,setItems]=useState([]),[unread,setUnread]=useState(0),[error,setError]=useState('');
 async function load(){try{const {data}=await api.get('/commerce/admin/notifications',{params:{limit:30}});setItems(data.items||[]);setUnread(data.unread_count||0);setError('')}catch(e){setError(e.response?.data?.detail||'Unable to load notifications')}}
 useEffect(()=>{
  load();
  let active=true,controller=null,retryTimer=null,fallbackTimer=null,failures=0;
  const base=(import.meta.env.VITE_API_URL||'/api/v1').const baseRaw=(import.meta.env.VITE_API_URL||'/api/v1');const base=baseRaw.endsWith('/')?baseRaw.slice(0,-1):baseRaw;;
  const pause=ms=>new Promise(resolve=>{retryTimer=setTimeout(resolve,ms)});
  async function connect(){
   while(active){
    try{
     controller=new AbortController();
     const token=useAuth.getState().token;
     const response=await fetch(`${base}/commerce/admin/notifications/events`,{
      headers:{Authorization:`Bearer ${token}`,Accept:'text/event-stream'},signal:controller.signal
     });
     if(!response.ok||!response.body)throw new Error(`Notification event stream unavailable (${response.status})`);
     failures=0;
     if(fallbackTimer){clearInterval(fallbackTimer);fallbackTimer=null}
     const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
     while(active){
      const {value,done}=await reader.read();if(done)break;
      buffer+=decoder.decode(value,{stream:true});let boundary;
      while((boundary=buffer.indexOf('\n\n'))>=0){
       const frame=buffer.slice(0,boundary);buffer=buffer.slice(boundary+2);
       const event=(frame.split('\n').find(line=>line.startsWith('event:'))||'').slice(6).trim();
       const data=frame.split('\n').filter(line=>line.startsWith('data:')).map(line=>line.slice(5).trim()).join('\n');
       if(data&&['notification','notification_delivery'].includes(event))load();
      }
     }
     try{reader.releaseLock()}catch{}
     if(active)throw new Error('Notification event stream closed');
    }catch(error){
     if(!active||error?.name==='AbortError')return;
     failures+=1;
     if(failures>=3&&!fallbackTimer)fallbackTimer=setInterval(()=>{if(document.visibilityState==='visible')load()},60000);
     await pause(Math.min(15000,1500*failures));
    }
   }
  }
  connect();
  return()=>{active=false;controller?.abort();clearTimeout(retryTimer);if(fallbackTimer)clearInterval(fallbackTimer)};
 },[]);
 useEffect(()=>{if(open)load()},[open]);
 async function markRead(n){try{await api.patch(`/commerce/admin/notifications/${n.id}/read`);await load();setOpen(false);onOpenOrders?.()}catch(e){setError(e.response?.data?.detail||'Unable to update notification')}}
 async function readAll(){try{await api.post('/commerce/admin/notifications/read-all');await load()}catch(e){setError('Unable to mark notifications read')}}
 return <div className="notification-center"><button className="icon-btn notification-trigger" aria-label={`Notifications, ${unread} unread`} onClick={()=>setOpen(v=>!v)}><Bell size={18}/>{unread>0&&<span className="notification-count">{unread>99?'99+':unread}</span>}</button>
 {open&&<><button className="notification-dismiss" aria-label="Close notifications" onClick={()=>setOpen(false)}></button><section className="notification-popover"><header><div><b>Notifications</b><small>{unread} unread</small></div><button className="btn btn-sm btn-link" onClick={readAll}><CheckCheck size={15}/> Mark all read</button></header>{error&&<div className="alert alert-warning m-2">{error}</div>}<div className="notification-list">{items.map(n=><button key={n.id} className={`notification-item ${n.is_read?'':'unread'}`} onClick={()=>markRead(n)}><span className="notification-icon"><ShoppingBag size={17}/></span><span className="notification-copy"><b>{n.title}</b><small>{n.message}</small><small>{new Date(n.created_at).toLocaleString('en-IN')} · Email: {n.email_status} · WhatsApp: {n.whatsapp_status}</small></span></button>)}{!items.length&&<p className="text-muted text-center p-3 mb-0">No notifications yet.</p>}</div></section></>}</div>
}
