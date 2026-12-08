import {useEffect,useState} from 'react';
import {api,useAuth} from './store/auth';
import {Star,Edit3,Trash2,Send} from 'lucide-react';

export function ProductReviewSummary({productId,onClick}){
 const [summary,setSummary]=useState({average_rating:0,total:0});
 useEffect(()=>{
  let active=true;
  api.get(`/reviews/products/${productId}`,{params:{page:1,page_size:1}})
   .then(({data})=>{if(active)setSummary({average_rating:Number(data.average_rating||0),total:Number(data.total||0)})})
   .catch(()=>{});
  return()=>{active=false};
 },[productId]);
 return <button type="button" className="product-review-summary" onClick={onClick} aria-label={summary.total? `Rated ${summary.average_rating.toFixed(1)} out of 5 from ${summary.total} reviews. Read customer reviews.`:'No customer reviews yet. View review section.'}>
  {summary.total>0?<><span className="review-summary-stars">★</span><b>{summary.average_rating.toFixed(1)}</b><span>{summary.total} review{summary.total===1?'':'s'}</span></>:<><span className="review-summary-new">New</span><span>No reviews yet</span></>}
  <span className="review-summary-link">Read reviews ↓</span>
 </button>
}

function Stars({value=0,interactive=false,onChange}){return <span className={`review-stars ${interactive?'interactive':''}`}>{[1,2,3,4,5].map(n=><button type="button" key={n} disabled={!interactive} onClick={()=>onChange?.(n)} aria-label={`${n} star${n>1?'s':''}`} className={n<=value?'filled':''}>★</button>)}</span>}
export default function ProductReviews({productId}){
 const token=useAuth(s=>s.token),user=useAuth(s=>s.user);
 const [data,setData]=useState({items:[],total:0,average_rating:0,rating_counts:{}}),[mine,setMine]=useState(null),[rating,setRating]=useState(5),[comment,setComment]=useState(''),[editing,setEditing]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[page,setPage]=useState(1);
 async function load(p=1){try{const {data}=await api.get(`/reviews/products/${productId}`,{params:{page:p,page_size:10}});setData(data);setPage(p)}catch(e){setError(e.response?.data?.detail||'Unable to load reviews')}}
 async function loadMine(){if(token&&user?.role==='customer'){try{const {data}=await api.get(`/reviews/products/${productId}/mine`);setMine(data);if(data){setRating(data.rating);setComment(data.comment)}}catch{}}else setMine(null)}
 useEffect(()=>{load(1);loadMine()},[productId,token,user?.role]);
 async function submit(e){e.preventDefault();setBusy(true);setError('');try{let response;if(mine)response=await api.put(`/reviews/${mine.id}`,{rating,comment});else response=await api.post(`/reviews/products/${productId}`,{rating,comment});setMine(response.data);setEditing(false);await load(page)}catch(e){setError(e.response?.data?.detail||'Unable to save review')}finally{setBusy(false)}}
 async function remove(){if(!mine||!window.confirm('Delete your review?'))return;try{await api.delete(`/reviews/${mine.id}`);setMine(null);setRating(5);setComment('');setEditing(false);await load(1)}catch(e){setError(e.response?.data?.detail||'Unable to delete review')}}
 const canReview=token&&user?.role==='customer';
 return <section className="product-reviews" id="product-reviews"><div className="reviews-heading"><div><small>REAL CUSTOMER FEEDBACK</small><h2>Customer reviews</h2></div><div className="reviews-score"><b>{Number(data.average_rating||0).toFixed(1)}</b><Stars value={Math.round(data.average_rating||0)}/><small>{data.total} review{data.total===1?'':'s'}</small></div></div>
 {error&&<div className="alert alert-danger">{error}</div>}
 {canReview&&<div className="review-compose"><div className="d-flex justify-content-between align-items-center flex-wrap gap-2"><b>{mine?'Your review':'Write a review'}</b>{mine&&!editing&&<div className="d-flex gap-2"><button className="btn btn-sm btn-outline-primary" onClick={()=>setEditing(true)}><Edit3 size={14}/> Edit</button><button className="btn btn-sm btn-outline-danger" onClick={remove}><Trash2 size={14}/> Delete</button></div>}</div>{(!mine||editing)&&<form onSubmit={submit} className="mt-2"><label className="form-label">Your rating</label><Stars value={rating} interactive onChange={setRating}/><label className="form-label d-block mt-2">Your comment</label><textarea className="form-control" rows="3" minLength="3" maxLength="3000" required value={comment} onChange={e=>setComment(e.target.value)} placeholder="Share your experience with this product…"/><small className="text-muted">3–3,000 characters. You can edit or delete your review later.</small><div className="d-flex gap-2 mt-2"><button className="btn btn-primary" disabled={busy}><Send size={14}/> {busy?'Saving…':mine?'Save changes':'Submit review'}</button>{editing&&<button type="button" className="btn btn-light" onClick={()=>{setEditing(false);setRating(mine.rating);setComment(mine.comment)}}>Cancel</button>}</div></form>}{mine&&!editing&&<div className="mt-2"><Stars value={mine.rating}/><p className="mb-1">{mine.comment}</p><small className="text-muted">Last updated {new Date(mine.updated_at).toLocaleDateString()}</small></div>}</div>}
 {!canReview&&<p className="review-signin">Sign in with your customer account to write and manage a review.</p>}
 <div className="review-list">{data.items.map(r=><article className="customer-review" key={r.id}><div className="d-flex justify-content-between gap-2 flex-wrap"><b>{r.customer_name}</b><span><Stars value={r.rating}/> {r.verified_purchase&&<small className="verified-purchase">Verified purchase</small>}</span></div><p>{r.comment}</p><small className="text-muted">{new Date(r.created_at).toLocaleDateString()}</small></article>)}{!data.items.length&&<p className="text-muted py-3">No customer reviews yet. Be the first to share your experience.</p>}</div>
 {data.total>10&&<div className="d-flex justify-content-between mt-3"><button className="btn btn-sm btn-outline-secondary" disabled={page<=1} onClick={()=>load(page-1)}>Previous</button><small>Page {page} of {Math.ceil(data.total/10)}</small><button className="btn btn-sm btn-outline-secondary" disabled={page*10>=data.total} onClick={()=>load(page+1)}>Next</button></div>}
 </section>
}
