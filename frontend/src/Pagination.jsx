import React from 'react';

/** Consistent accessible pagination control for server- or client-paginated lists. */
export default function Pagination({page=1,pageSize=20,total=0,onPageChange,onPageSizeChange, pageSizeOptions=[10,20,50,100],label='records'}) {
 const pages=Math.max(1,Math.ceil((Number(total)||0)/pageSize));
 const current=Math.min(Math.max(1,page),pages);
 const start=total?((current-1)*pageSize)+1:0;
 const end=Math.min(current*pageSize,total);
 const windowStart=Math.max(1,Math.min(current-2,pages-4));
 const nums=Array.from({length:Math.min(5,pages)},(_,i)=>windowStart+i);
 return <div className="mm-pagination" aria-label="Pagination controls">
  <div className="mm-pagination-info">Showing <b>{start}–{end}</b> of <b>{total}</b> {label}</div>
  <div className="mm-pagination-actions">
   {onPageSizeChange&&<label className="mm-page-size">Rows <select value={pageSize} onChange={e=>onPageSizeChange(Number(e.target.value))}>{pageSizeOptions.map(n=><option key={n} value={n}>{n}</option>)}</select></label>}
   <button type="button" className="mm-page-btn" onClick={()=>onPageChange(1)} disabled={current===1} aria-label="First page">«</button>
   <button type="button" className="mm-page-btn" onClick={()=>onPageChange(current-1)} disabled={current===1}>Previous</button>
   {nums.map(n=><button type="button" key={n} className={`mm-page-btn ${n===current?'active':''}`} onClick={()=>onPageChange(n)} aria-current={n===current?'page':undefined}>{n}</button>)}
   <button type="button" className="mm-page-btn" onClick={()=>onPageChange(current+1)} disabled={current===pages}>Next</button>
   <button type="button" className="mm-page-btn" onClick={()=>onPageChange(pages)} disabled={current===pages} aria-label="Last page">»</button>
  </div>
 </div>
}
