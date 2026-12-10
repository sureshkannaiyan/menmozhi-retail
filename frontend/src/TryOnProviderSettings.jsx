import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {Cpu,RefreshCw,Save,ShieldCheck} from 'lucide-react';

export default function TryOnProviderSettings(){
 const [settings,setSettings]=useState({active_provider:'gpt',providers:[]});
 const [selected,setSelected]=useState('gpt');
 const [busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[error,setError]=useState(''),[notice,setNotice]=useState('');
 async function load(){
  setLoading(true);setError('');
  try{const {data}=await api.get('/tryon/admin/provider');setSettings(data);setSelected(data.active_provider||'gpt')}
  catch(e){setError(e.response?.data?.detail||'Unable to load Virtual Try-On provider settings')}
  finally{setLoading(false)}
 }
 useEffect(()=>{load()},[]);
 async function save(e){
  e.preventDefault();setBusy(true);setError('');setNotice('');
  try{const {data}=await api.put('/tryon/admin/provider',{provider:selected});setSettings(data);setSelected(data.active_provider);setNotice('Virtual Try-On provider updated for all accounts.')}
  catch(e){setError(e.response?.data?.detail||'Unable to update provider')}
  finally{setBusy(false)}
 }
 return <section className="panel-card mb-3">
  <div className="panel-heading"><div><h5><Cpu size={17} className="me-2"/>Virtual Try-On model provider</h5><p>Select the image service used by all retailer, staff, customer and kiosk try-on requests.</p></div><span className="status-chip"><ShieldCheck size={14} className="me-1"/>Super Admin</span></div>
  {error&&<div className="alert alert-danger py-2" role="alert">{error}</div>}
  {notice&&<div className="alert alert-success py-2" role="status">{notice}</div>}
  <form onSubmit={save}>
   <div className="row g-3 align-items-end">
    <div className="col-lg-6"><label className="form-label">Active provider</label><select className="form-select" value={selected} onChange={e=>setSelected(e.target.value)} disabled={loading||busy}>
      {(settings.providers||[]).map(p=><option value={p.id} key={p.id}>{p.label}{p.configured?' · API key configured':' · API key missing'}</option>)}
    </select><small className="text-muted">The selected provider is applied globally to every Virtual Try-On entry point.</small></div>
    <div className="col-lg-3"><div className="small text-muted">Selected provider status</div><b>{settings.providers?.find(p=>p.id===selected)?.configured?'API key configured':'API key missing'}</b></div>
    <div className="col-lg-3"><button className="btn btn-primary w-100" disabled={loading||busy||!settings.providers?.find(p=>p.id===selected)?.configured||selected===settings.active_provider}><Save size={15} className="me-1"/>{busy?'Saving…':'Apply provider'}</button></div>
   </div>
  </form>
  <div className="alert alert-info py-2 small mt-3 mb-0"><b>API key security:</b> Keys are read only from the backend server's <code>.env</code> file. This dashboard never receives, stores or displays API keys. After changing a key in <code>backend/.env</code>, restart both the API service and the Virtual Try-On worker. Retailers, staff and customers cannot see which provider is active.</div>
  {loading&&<div className="small text-muted mt-2"><RefreshCw size={13} className="me-1"/>Loading provider settings…</div>}
 </section>
}
