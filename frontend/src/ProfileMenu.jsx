import {useEffect,useRef,useState} from 'react';
import {api,useAuth} from './store/auth';
import {UserRound,Settings,LogOut,KeyRound,MapPin,ChevronDown,X,ShieldCheck,Save} from 'lucide-react';

const roleLabel=role=>({super_admin:'Super Admin',admin:'Retailer',end_user:'Staff',customer:'Customer'})[role]||String(role||'User').replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase());

export default function ProfileMenu({canManageSettings}){
 const user=useAuth(s=>s.user),logout=useAuth(s=>s.logout); const [settingsAccess,setSettingsAccess]=useState(canManageSettings??['admin','super_admin'].includes(user?.role));
 useEffect(()=>{if(canManageSettings!==undefined){setSettingsAccess(!!canManageSettings);return}if(!user)return;api.get('/my/permissions').then(({data})=>setSettingsAccess((data.permissions||[]).includes('storefront.manage'))).catch(()=>setSettingsAccess(['admin','super_admin'].includes(user?.role)))},[canManageSettings,user?.id]);
 const [open,setOpen]=useState(false),[tab,setTab]=useState('profile'),[busy,setBusy]=useState(false),[msg,setMsg]=useState(''),[err,setErr]=useState('');
 const ref=useRef(null);
 const [form,setForm]=useState({full_name:'',phone:'',door_number:'',building_name:'',street_name:'',city:'',state:'',pincode:'',country:'India'});
 const [pw,setPw]=useState({current_password:'',new_password:''});
 useEffect(()=>{
  if(!open)return;
  setErr('');setMsg('');
  api.get('/profile').then(({data})=>setForm(v=>({...v,...data,door_number:data.door_number||data.address_line1||'',building_name:data.building_name||'',street_name:data.street_name||data.address_line2||''})))
   .catch(e=>setErr(e.response?.data?.detail||'Unable to load profile'));
 },[open]);
 useEffect(()=>{
  const handler=e=>{if(ref.current&&!ref.current.contains(e.target))setOpen(false)};
  const key=e=>{if(e.key==='Escape')setOpen(false)};
  document.addEventListener('mousedown',handler);document.addEventListener('keydown',key);
  return()=>{document.removeEventListener('mousedown',handler);document.removeEventListener('keydown',key)};
 },[]);
 async function save(e){
  e.preventDefault();setBusy(true);setErr('');setMsg('');
  try{await api.put('/profile',{...form,address_line1:form.door_number,address_line2:form.street_name});setMsg('Your profile details have been saved.')}
  catch(e){setErr(e.response?.data?.detail||'Unable to save profile')}
  finally{setBusy(false)}
 }
 async function changePassword(e){
  e.preventDefault();setBusy(true);setErr('');setMsg('');
  try{await api.post('/profile/password',pw);setMsg('Password updated. Please sign in again.');setTimeout(()=>logout(),900)}
  catch(e){setErr(e.response?.data?.detail||'Unable to update password')}
  finally{setBusy(false)}
 }
 const update=(key,value)=>setForm(v=>({...v,[key]:value}));
 return <div className="profile-menu-wrap" ref={ref}>
  <button className="profile-avatar-trigger" aria-label="Open profile menu" aria-expanded={open} onClick={()=>setOpen(v=>!v)}>
   <span>{(user?.full_name||'U').trim().charAt(0).toUpperCase()}</span><ChevronDown size={14}/>
  </button>
  {open&&<section className="profile-popover" role="dialog" aria-label="User account">
   <header className="profile-popover-head">
    <div className="profile-identity">
     <div className="profile-large-avatar">{(user?.full_name||'U').trim().charAt(0).toUpperCase()}</div>
     <div className="profile-identity-copy"><b>{user?.full_name||'Account'}</b><span>{user?.email}</span><small><ShieldCheck size={12}/>{roleLabel(user?.role)}</small></div>
    </div>
    <button className="profile-close" onClick={()=>setOpen(false)} aria-label="Close profile"><X size={17}/></button>
   </header>
   <nav className="profile-tabs" aria-label="Profile sections">
    <button type="button" className={tab==='profile'?'active':''} onClick={()=>{setTab('profile');setErr('');setMsg('')}}><UserRound size={15}/> Account</button>
    <button type="button" className={tab==='address'?'active':''} onClick={()=>{setTab('address');setErr('');setMsg('')}}><MapPin size={15}/> Address</button>
    <button type="button" className={tab==='password'?'active':''} onClick={()=>{setTab('password');setErr('');setMsg('')}}><KeyRound size={15}/> Security</button>
   </nav>
   <div className="profile-popover-body">
    {err&&<div className="alert alert-danger py-2" role="alert">{err}</div>}
    {msg&&<div className="alert alert-success py-2" role="status">{msg}</div>}
    {tab==='profile'&&<form onSubmit={save}>
     <div className="profile-panel-intro"><b>Personal information</b><span>Update the name and contact number associated with this account.</span></div>
     <label>Full name</label><input className="form-control" required value={form.full_name||''} onChange={e=>update('full_name',e.target.value)}/>
     <label>Mobile number</label><input className="form-control" inputMode="tel" value={form.phone||''} onChange={e=>update('phone',e.target.value)} placeholder="Enter mobile number"/>
     <label>Email address</label><input className="form-control" value={user?.email||''} readOnly aria-readonly="true"/>
     <button className="profile-save-btn" disabled={busy}><Save size={15}/>{busy?'Saving…':'Save account details'}</button>
    </form>}
    {tab==='address'&&<form onSubmit={save}>
     <div className="profile-panel-intro"><b>Address details</b><span>Keep delivery and billing contact details up to date.</span></div>
     <div className="profile-field-grid">
      <div><label>Door number</label><input className="form-control" value={form.door_number||''} onChange={e=>update('door_number',e.target.value)}/></div>
      <div><label>Building name</label><input className="form-control" value={form.building_name||''} onChange={e=>update('building_name',e.target.value)}/></div>
      <div className="profile-field-wide"><label>Street name</label><input className="form-control" value={form.street_name||''} onChange={e=>update('street_name',e.target.value)}/></div>
      <div><label>Village / Town / City</label><input className="form-control" value={form.city||''} onChange={e=>update('city',e.target.value)}/></div>
      <div><label>State / UT</label><input className="form-control" value={form.state||''} onChange={e=>update('state',e.target.value)}/></div>
      <div><label>Postal code</label><input className="form-control" value={form.pincode||''} onChange={e=>update('pincode',e.target.value)}/></div>
      <div><label>Country</label><input className="form-control" value={form.country||''} onChange={e=>update('country',e.target.value)}/></div>
     </div>
     <button className="profile-save-btn" disabled={busy}><Save size={15}/>{busy?'Saving…':'Save address'}</button>
    </form>}
    {tab==='password'&&<form onSubmit={changePassword}>
     <div className="profile-panel-intro"><b>Account security</b><span>Choose a strong password that you do not use on other services.</span></div>
     <label>Current password</label><input type="password" autoComplete="current-password" className="form-control" required value={pw.current_password} onChange={e=>setPw(v=>({...v,current_password:e.target.value}))}/>
     <label>New password</label><input type="password" autoComplete="new-password" className="form-control" minLength="10" required value={pw.new_password} onChange={e=>setPw(v=>({...v,new_password:e.target.value}))}/>
     <small className="profile-password-hint">Use at least 10 characters.</small>
     <button className="profile-save-btn" disabled={busy}><KeyRound size={15}/>{busy?'Updating…':'Update password'}</button>
    </form>}
   </div>
   <footer className="profile-popover-footer">
    {settingsAccess&&<button type="button" onClick={()=>{setOpen(false);window.location.href='/storefront-settings'}}><Settings size={15}/> Storefront settings</button>}
    <button type="button" className="profile-signout-btn" onClick={logout}><LogOut size={15}/> Sign out</button>
   </footer>
  </section>}
 </div>
}
