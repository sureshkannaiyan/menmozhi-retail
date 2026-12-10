import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {Cpu,RefreshCw,Save,ShieldCheck,KeyRound,Trash2,LockKeyhole} from 'lucide-react';

const EMPTY_KEYS={gpt:'',genlook:'',pruna:''};

export default function TryOnProviderSettings(){
 const [settings,setSettings]=useState({active_provider:'gpt',providers:[],encryption_configured:false});
 const [selected,setSelected]=useState('gpt');
 const [apiKeys,setApiKeys]=useState(EMPTY_KEYS);
 const [busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[credentialBusy,setCredentialBusy]=useState('');
 const [error,setError]=useState(''),[notice,setNotice]=useState('');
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
 async function saveApiKey(provider){
  const apiKey=(apiKeys[provider]||'').trim();
  if(!apiKey){setError(provider==='gemini_nano_banana_3'?'Paste the Google Cloud service-account JSON before saving.':'Enter the API key before saving.');return}
  setCredentialBusy(provider);setError('');setNotice('');
  try{
   const {data}=await api.put('/tryon/admin/provider/credentials',{provider,api_key:apiKey});
   setSettings(data);setApiKeys(v=>({...v,[provider]:''}));
   setNotice(provider==='gemini_nano_banana_3'?'Google Cloud service-account credentials encrypted and saved. The full credential will not be displayed again.':'API key encrypted and saved. The full key will not be displayed again.');
  }catch(e){setError(e.response?.data?.detail||'Unable to save this API key')}
  finally{setCredentialBusy('')}
 }
 async function removeApiKey(provider){
  setCredentialBusy(provider);setError('');setNotice('');
  try{
   const {data}=await api.delete('/tryon/admin/provider/credentials/'+provider);
   setSettings(data);
   setNotice('Dashboard-managed key removed. The server .env key, if present, remains available as fallback.');
  }catch(e){setError(e.response?.data?.detail||'Unable to remove this API key')}
  finally{setCredentialBusy('')}
 }
 const providerStatus=p=>p.credential_source==='dashboard'?'Encrypted in dashboard':p.credential_source==='environment'?'Configured in server .env':p.credential_source==='dashboard_unavailable'?'Saved but unavailable':'Not configured';
 return <section className="panel-card mb-3">
  <div className="panel-heading"><div><h5><Cpu size={17} className="me-2"/>Virtual Try-On model provider</h5><p>Configure provider credentials and select the image service used by all retailer, staff, customer and kiosk try-on requests.</p></div><span className="status-chip"><ShieldCheck size={14} className="me-1"/>Super Admin</span></div>
  {error&&<div className="alert alert-danger py-2" role="alert">{error}</div>}
  {notice&&<div className="alert alert-success py-2" role="status">{notice}</div>}
  <div className="border rounded-3 p-3 mb-3">
   <div className="d-flex align-items-center gap-2 mb-2"><LockKeyhole size={17}/><b>AI provider API keys</b></div>
   <p className="small text-muted mb-3">Enter or rotate your provider API keys here. Keys are encrypted on the server before being stored. They are never returned by the API or shown again after saving. Existing keys in the backend .env file continue to work as a fallback.</p>
   {!settings.encryption_configured&&<div className="alert alert-warning py-2 small">
    <b>One-time server setup required.</b> Add <code>AI_CREDENTIALS_ENCRYPTION_KEY</code> to the backend .env file, then restart both the FastAPI service and RQ worker. Generate the key with:
    <code className="d-block mt-1">python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"</code>
    Keep a secure backup of this value. Without it, dashboard key storage remains disabled.
   </div>}
   <div className="row g-3">
    {(settings.providers||[]).map(p=><div className="col-12 col-xl-4" key={p.id}>
     <div className="h-100 border rounded-3 p-3">
      <div className="d-flex flex-wrap justify-content-between align-items-start gap-2 mb-2">
       <b>{p.label}</b>
       <span className={`badge ${p.configured?'text-bg-success':'text-bg-secondary'}`}>{p.configured?'Configured':'Missing credentials'}</span>
      </div>
      <div className="small text-muted mb-2">{providerStatus(p)}</div>
      <label className="form-label small" htmlFor={`tryon-key-${p.id}`}>API key</label>
      <input id={`tryon-key-${p.id}`} className="form-control mb-2" type="password" autoComplete="new-password" spellCheck="false" placeholder={p.credential_source==='dashboard'?'Enter a new key to rotate':'Paste API key'} value={apiKeys[p.id]||''} onChange={e=>setApiKeys(v=>({...v,[p.id]:e.target.value}))} disabled={!settings.encryption_configured||credentialBusy===p.id}/>
      <div className="d-flex flex-wrap gap-2">
       <button type="button" className="btn btn-outline-primary btn-sm" onClick={()=>saveApiKey(p.id)} disabled={!settings.encryption_configured||credentialBusy===p.id||!(apiKeys[p.id]||'').trim()}>
        <Save size={14} className="me-1"/>{credentialBusy===p.id?'Saving…':'Save key'}
       </button>
       {(p.credential_source==='dashboard'||p.credential_source==='dashboard_unavailable')&&<button type="button" className="btn btn-outline-danger btn-sm" onClick={()=>removeApiKey(p.id)} disabled={credentialBusy===p.id}>
        <Trash2 size={14} className="me-1"/>Remove saved key
       </button>}
      </div>
     </div>
    </div>)}
   </div>
  </div>
  <form onSubmit={save}>
   <div className="row g-3 align-items-end">
    <div className="col-lg-6"><label className="form-label">Active provider</label><select className="form-select" value={selected} onChange={e=>setSelected(e.target.value)} disabled={loading||busy}>
      {(settings.providers||[]).map(p=><option value={p.id} key={p.id}>{p.label}{p.configured?' · configured':' · key missing'}</option>)}
    </select><small className="text-muted">The selected provider is applied globally to every Virtual Try-On entry point.</small></div>
    <div className="col-lg-3"><div className="small text-muted">Selected provider status</div><b>{settings.providers?.find(p=>p.id===selected)?.configured?'API key configured':'API key missing'}</b></div>
    <div className="col-lg-3"><button className="btn btn-primary w-100" disabled={loading||busy||!settings.providers?.find(p=>p.id===selected)?.configured||selected===settings.active_provider}><Save size={15} className="me-1"/>{busy?'Saving…':'Apply provider'}</button></div>
   </div>
  </form>
  <div className="alert alert-info py-2 small mt-3 mb-0"><b>Security:</b> Only Super Admin can manage provider credentials. API keys are encrypted in the backend database. Retailers, staff and customers cannot view credentials or the active provider. Keep the encryption key backed up; losing it makes dashboard-stored API keys unrecoverable.</div>
  {loading&&<div className="small text-muted mt-2"><RefreshCw size={13} className="me-1"/>Loading provider settings…</div>}
 </section>
}
