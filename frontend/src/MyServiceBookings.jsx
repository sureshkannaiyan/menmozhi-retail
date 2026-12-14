import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {CalendarDays,ArrowLeft,Star,Edit2} from 'lucide-react';

export default function MyServiceBookings(){
 const [items,setItems]=useState([]);
 const [error,setError]=useState('');
 const [reviews,setReviews]=useState({});
 const [drafts,setDrafts]=useState({});
 const [editing,setEditing]=useState({});
 const [busy,setBusy]=useState({});

 useEffect(()=>{
  api.get('/marketplace/bookings').then(async r=>{
   const rows=r.data.items||[];
   setItems(rows);
   const ids=[...new Set(rows.filter(x=>x.status==='completed').map(x=>x.service_id))];
   const results=await Promise.all(ids.map(async id=>{
    try{const res=await api.get('/reviews/services/'+id+'/mine');return [id,res.data||[]]}
    catch{return [id,[]]}
   }));
   const map={};
   results.forEach(([id,list])=>list.forEach(review=>map[review.booking_id]=review));
   setReviews(map);
  }).catch(e=>setError(e.response?.data?.detail||'Sign in as a customer to view your bookings.'));
 },[]);

 function change(id,key,value){
  setDrafts(old=>({...old,[id]:{...(old[id]||{rating:5,comment:''}),[key]:value}}));
 }
 function startEdit(booking){
  const review=reviews[booking.id];
  setDrafts(old=>({...old,[booking.id]:{rating:review.rating,comment:review.comment}}));
  setEditing(old=>({...old,[booking.id]:true}));
  setError('');
 }
 async function saveReview(booking){
  const draft=drafts[booking.id]||{rating:5,comment:''};
  setBusy(old=>({...old,[booking.id]:true}));
  setError('');
  try{
   const existing=reviews[booking.id];
   const {data}=existing
    ? await api.put('/reviews/'+existing.id,draft)
    : await api.post('/reviews/services/'+booking.service_id,{booking_id:booking.id,...draft});
   setReviews(old=>({...old,[booking.id]:data}));
   setEditing(old=>({...old,[booking.id]:false}));
  }catch(e){
   setError(e.response?.data?.detail||'Unable to save review.');
  }finally{
   setBusy(old=>({...old,[booking.id]:false}));
  }
 }

 return <main className="container py-4" style={{maxWidth:900}}>
  <a href="/shop" className="btn btn-link px-0"><ArrowLeft size={16}/> Back to marketplace</a>
  <h2>My service bookings</h2>
  <p className="text-muted">Track appointment and service requests.</p>
  {error&&<div className="alert alert-warning">{error}</div>}
  <div className="panel-card">
   {items.map(b=><div className="border-bottom py-3" key={b.id}>
    <div className="d-flex justify-content-between gap-2">
     <div><b>{b.service_name}</b><div className="small text-muted">{b.booking_number}</div>
      <div className="small mt-1"><CalendarDays size={14}/> {new Date(b.starts_at).toLocaleString('en-IN')}</div>
     </div>
     <span className="badge text-bg-light">{b.status}</span>
    </div>
    {b.customer_note&&<p className="small text-muted mt-2 mb-0">{b.customer_note}</p>}
    {b.status==='completed'&&(
     reviews[b.id]&&!editing[b.id]
      ? <div className="d-flex align-items-center justify-content-between flex-wrap gap-2 mt-3">
         <div className="alert alert-success mb-0 py-2">Review submitted · {'★'.repeat(reviews[b.id].rating)}</div>
         <button className="btn btn-outline-primary btn-sm" onClick={()=>startEdit(b)}><Edit2 size={14}/> Edit review</button>
        </div>
      : <div className="border rounded p-3 mt-3">
         <h6 className="mb-2">{reviews[b.id]?'Edit your review':'Review this completed service'}</h6>
         <label className="form-label small">Rating</label>
         <select className="form-select mb-2" value={drafts[b.id]?.rating??5} onChange={e=>change(b.id,'rating',Number(e.target.value))}>
          {[5,4,3,2,1].map(n=><option key={n} value={n}>{n} star{n>1?'s':''}</option>)}
         </select>
         <label className="form-label small">Your review</label>
         <textarea className="form-control" rows="2" minLength="3" maxLength="3000" value={drafts[b.id]?.comment||''} onChange={e=>change(b.id,'comment',e.target.value)} placeholder="Share your experience (3–3,000 characters)"/>
         <div className="d-flex gap-2 mt-2">
          <button className="btn btn-primary btn-sm" disabled={busy[b.id]||String(drafts[b.id]?.comment||'').trim().length<3} onClick={()=>saveReview(b)}><Star size={14}/> {busy[b.id]?'Saving…':reviews[b.id]?'Save changes':'Submit review'}</button>
          {reviews[b.id]&&<button className="btn btn-outline-secondary btn-sm" onClick={()=>setEditing(old=>({...old,[b.id]:false}))}>Cancel</button>}
         </div>
        </div>
    )}
   </div>)}
   {!items.length&&!error&&<div className="text-center text-muted py-5">No service bookings yet.</div>}
  </div>
 </main>;
}
