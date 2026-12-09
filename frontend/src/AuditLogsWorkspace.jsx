import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {RefreshCw,Search,ClipboardList} from 'lucide-react';
import Pagination from './Pagination';

const pretty=value=>String(value||'').split('_').map(part=>part?part[0].toUpperCase()+part.slice(1):'').join(' ');

export default function AuditLogsWorkspace(){
 const [items,setItems]=useState([]);
 const [search,setSearch]=useState('');
 const [action,setAction]=useState('');
 const [resourceType,setResourceType]=useState('');
 const [startDate,setStartDate]=useState('');
 const [endDate,setEndDate]=useState('');
 const [page,setPage]=useState(1);
 const [pageSize,setPageSize]=useState(25);
 const [total,setTotal]=useState(0);
 const [loading,setLoading]=useState(false);
 const [error,setError]=useState('');

 async function load(){
  setLoading(true);setError('');
  try{
   const {data}=await api.get('/audit-logs',{params:{
    page,page_size:pageSize,search:search.trim()||undefined,action:action||undefined,
    resource_type:resourceType||undefined,start_date:startDate||undefined,end_date:endDate||undefined
   }});
   setItems(data.items||[]);setTotal(data.total||0);
  }catch(err){setError(err.response?.data?.detail||'Unable to load audit logs.')}
  finally{setLoading(false)}
 }
 useEffect(()=>{setPage(1)},[search,action,resourceType,startDate,endDate,pageSize]);
 useEffect(()=>{load()},[search,action,resourceType,startDate,endDate,page,pageSize]);

 return <div className="panel-card audit-logs-workspace">
  <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
   <div><h5><ClipboardList size={17}/> Audit logs</h5><p>Account, role, order and system actions recorded across retailers.</p></div>
   <button type="button" className="btn btn-outline-primary btn-sm" onClick={load} disabled={loading}><RefreshCw size={14}/> Refresh</button>
  </div>
  <div className="audit-log-filters">
   <div className="audit-log-search"><Search size={15}/><input className="form-control" placeholder="Search actor, action or record ID" value={search} onChange={e=>setSearch(e.target.value)}/></div>
   <select className="form-select" value={resourceType} onChange={e=>setResourceType(e.target.value)}><option value="">All resources</option>{['user','role','product','order','invoice','branch','business','setting'].map(v=><option value={v} key={v}>{pretty(v)}</option>)}</select>
   <input className="form-control" placeholder="Action (exact)" value={action} onChange={e=>setAction(e.target.value)}/>
   <label><span>From</span><input type="date" className="form-control" value={startDate} max={endDate||undefined} onChange={e=>setStartDate(e.target.value)}/></label>
   <label><span>To</span><input type="date" className="form-control" value={endDate} min={startDate||undefined} onChange={e=>setEndDate(e.target.value)}/></label>
  </div>
  {error&&<div className="alert alert-danger" role="alert">{error}</div>}
  <div className="table-responsive">
   <table className="table align-middle audit-log-table">
    <thead><tr><th>Date / time</th><th>Actor</th><th>Action</th><th>Resource</th><th>Record</th><th>Changes</th></tr></thead>
    <tbody>
     {items.map(item=><tr key={item.id}>
      <td><time>{item.created_at?new Date(item.created_at).toLocaleString('en-IN'):'—'}</time></td>
      <td><b>{item.actor_name||'System'}</b><small className="d-block text-muted">{item.actor_email||''}</small></td>
      <td>{pretty(item.action)}</td><td>{pretty(item.resource_type)}</td><td><code>{item.resource_id||'—'}</code></td>
      <td><details><summary>View</summary><pre>{JSON.stringify({before:item.before_data,after:item.after_data,reason:item.reason,ip:item.ip_address},null,2)}</pre></details></td>
     </tr>)}
     {!items.length&&<tr><td colSpan="6" className="text-center text-muted py-4">{loading?'Loading audit logs…':'No audit records match these filters.'}</td></tr>}
    </tbody>
   </table>
  </div>
  <Pagination page={page} pageSize={pageSize} total={total} onPageChange={setPage} onPageSizeChange={value=>{setPageSize(value);setPage(1)}} label="audit records"/>
 </div>;
}
