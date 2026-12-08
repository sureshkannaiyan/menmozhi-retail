import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {FolderTree,Plus,RefreshCw,Tags,Edit3,X} from 'lucide-react';

const EMPTY={name:'',slug:'',description:'',parent_id:'',sort_order:0,is_active:true};

function makeSlug(value){
 return String(value||'').trim().toLowerCase()
  .normalize('NFKD').replace(/[\u0300-\u036f]/g,'')
  .replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'').slice(0,140);
}
function errorMessage(error){
 const detail=error?.response?.data?.detail;
 return typeof detail==='string'?detail:(detail?.message||'Unable to save category.');
}

export default function CategoryWorkspace(){
 const [rows,setRows]=useState([]);
 const [form,setForm]=useState(EMPTY);
 const [editing,setEditing]=useState(null);
 const [open,setOpen]=useState(false);
 const [busy,setBusy]=useState(false);
 const [loading,setLoading]=useState(false);
 const [includeInactive,setIncludeInactive]=useState(true);
 const [notice,setNotice]=useState('');
 const [error,setError]=useState('');

 async function load(){
  setLoading(true);setError('');
  try{
   const {data}=await api.get('/categories',{params:{include_inactive:includeInactive}});
   setRows(data||[]);
  }catch(e){setError(errorMessage(e)||'Unable to load categories.');}
  finally{setLoading(false);}
 }
 useEffect(()=>{load()},[includeInactive]);
 const rootRows=rows.filter(row=>!row.parent_id);
 const childrenFor=id=>rows.filter(row=>row.parent_id===id);

 function create(){
  setEditing(null);setForm(EMPTY);setError('');setNotice('');setOpen(true);
 }
 function edit(row){
  setEditing(row);setForm({
   name:row.name||'',slug:row.slug||'',description:row.description||'',
   parent_id:row.parent_id||'',sort_order:row.sort_order??0,is_active:row.is_active!==false
  });setError('');setNotice('');setOpen(true);
 }
 function close(){
  setOpen(false);setEditing(null);setForm(EMPTY);setError('');
 }
 async function save(event){
  event.preventDefault();setBusy(true);setError('');setNotice('');
  const name=form.name.trim();
  const payload={
   name,slug:form.slug.trim()||makeSlug(name),
   description:form.description.trim()||null,
   parent_id:form.parent_id||null,
   sort_order:Number(form.sort_order)||0,
   is_active:!!form.is_active
  };
  try{
   if(editing)await api.patch(`/categories/${editing.id}`,payload);
   else await api.post('/categories',payload);
   setNotice(editing?'Category updated successfully.':'Category created successfully.');
   close();await load();
  }catch(e){setError(errorMessage(e));}
  finally{setBusy(false);}
 }

 return <div className="category-workspace">
  <div className="welcome-row">
   <div><h3>Category management</h3><p>Create, edit, organise and activate product categories for your catalogue.</p></div>
   <div className="d-flex gap-2">
    <button type="button" className="btn btn-outline-primary" onClick={load} disabled={loading}><RefreshCw size={16} className={loading?'spin':''}/> Refresh</button>
    <button type="button" className="btn btn-primary" onClick={create}><Plus size={17}/> Add category</button>
   </div>
  </div>
  {notice&&<div className="alert alert-success py-2">{notice}</div>}
  {error&&!open&&<div className="alert alert-danger py-2 d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
  <div className="panel-card">
   <div className="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-3">
    <div><h5 className="mb-1">Product categories</h5><p className="text-muted mb-0 small">Edit opens a dedicated form so changes are easy to review before saving.</p></div>
    <label className="d-flex align-items-center gap-2 small text-muted"><input type="checkbox" checked={includeInactive} onChange={e=>setIncludeInactive(e.target.checked)}/> Show inactive</label>
   </div>
   <div className="category-list">
    {rootRows.map(row=><div className="category-tree-group" key={row.id}>
     <div className="category-row category-row-main">
      <div className="category-row-icon"><FolderTree size={18}/></div>
      <div className="category-row-info"><b>{row.name}</b><span>{row.slug} · Main category</span></div>
      <span className={`status-chip ${row.is_active===false?'muted-chip':''}`}>{row.is_active===false?'Inactive':'Active'}</span>
      <button type="button" className="btn btn-sm btn-outline-primary" onClick={()=>edit(row)}><Edit3 size={14}/> Edit</button>
     </div>
     {childrenFor(row.id).map(child=><div className="category-row category-row-child" key={child.id}>
      <div className="category-row-icon"><Tags size={16}/></div>
      <div className="category-row-info"><b>{child.name}</b><span>{child.slug} · Subcategory of {row.name}</span></div>
      <span className={`status-chip ${child.is_active===false?'muted-chip':''}`}>{child.is_active===false?'Inactive':'Active'}</span>
      <button type="button" className="btn btn-sm btn-outline-primary" onClick={()=>edit(child)}><Edit3 size={14}/> Edit</button>
     </div>)}
    </div>)}
    {rows.filter(row=>row.parent_id&&!rows.some(parent=>parent.id===row.parent_id)).map(row=><div className="category-row" key={row.id}>
     <div className="category-row-icon"><Tags size={16}/></div><div className="category-row-info"><b>{row.name}</b><span>{row.slug} · Parent category unavailable</span></div>
     <span className="status-chip muted-chip">Needs review</span><button type="button" className="btn btn-sm btn-outline-primary" onClick={()=>edit(row)}><Edit3 size={14}/> Edit</button>
    </div>)}
    {!rows.length&&<div className="text-center text-muted py-5">{loading?'Loading categories…':'No categories found. Add your first category.'}</div>}
   </div>
  </div>
  {open&&<div className="category-modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)close()}}>
   <section className="category-modal" role="dialog" aria-modal="true" aria-labelledby="category-editor-title">
    <header className="category-modal-head"><div><span className="tryon-eyebrow"><FolderTree size={14}/> CATALOGUE SETTINGS</span><h4 id="category-editor-title">{editing?'Edit category':'Add category'}</h4><p>Changes are saved to the shared product catalogue.</p></div><button type="button" className="category-modal-close" aria-label="Close" onClick={close}><X size={19}/></button></header>
    {error&&<div className="alert alert-danger py-2 d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
    <form onSubmit={save} className="category-editor-form">
     <label>Category name<input autoFocus className="form-control" required maxLength="120" value={form.name} onChange={e=>setForm(v=>({...v,name:e.target.value}))} placeholder="e.g. Sarees"/></label>
     <label>Slug<input className="form-control" maxLength="140" value={form.slug} onChange={e=>setForm(v=>({...v,slug:e.target.value}))} placeholder="Auto-generated from category name when blank"/></label>
     <label>Description<textarea className="form-control" rows="3" value={form.description} onChange={e=>setForm(v=>({...v,description:e.target.value}))} placeholder="Optional category description"/></label>
     <div className="row g-3">
      <div className="col-sm-6"><label>Sort order<input className="form-control" type="number" step="1" value={form.sort_order} onChange={e=>setForm(v=>({...v,sort_order:e.target.value}))}/></label></div>
      <div className="col-sm-6"><label>Parent category <small className="text-muted">Choose a main category to create a subcategory</small><select className="form-select" value={form.parent_id} onChange={e=>setForm(v=>({...v,parent_id:e.target.value}))}><option value="">No parent · Main category</option>{rootRows.filter(r=>r.id!==editing?.id).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label></div>
     </div>
     <label className="category-active-toggle"><input type="checkbox" checked={form.is_active} onChange={e=>setForm(v=>({...v,is_active:e.target.checked}))}/> Category is active and selectable in the catalogue</label>
     <footer className="category-editor-actions"><button type="button" className="btn btn-light" onClick={close} disabled={busy}>Cancel</button><button className="btn btn-primary" disabled={busy||!form.name.trim()}>{busy?'Saving…':editing?'Save changes':'Create category'}</button></footer>
    </form>
   </section>
  </div>}
 </div>;
}
