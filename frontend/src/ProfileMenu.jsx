import {useEffect,useRef,useState} from 'react';
import {api,useAuth} from './store/auth';
import {UserRound,Settings,LogOut,KeyRound,MapPin,ChevronDown,X,ShieldCheck,Save,ShoppingBag,Package,CalendarDays,Activity} from 'lucide-react';

const roleLabel=role=>({super_admin:'Super Admin',admin:'Retailer',end_user:'Staff',customer:'Customer'})[role]||String(role||'User').replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase());

export default function ProfileMenu({canManageSettings}){
 const user=useAuth(s=>s.user),logout=useAuth(s=>s.logout); const [settingsAccess,setSettingsAccess]=useState(canManageSettings??['admin','super_admin'].includes(user?.role));
 useEffect(()=>{if(canManageSettings!==undefined){setSettingsAccess(!!canManageSettings);return}if(!user)return;api.get('/my/permissions').then(({data})=>setSettingsAccess((data.permissions||[]).includes('storefront.manage'))).catch(()=>setSettingsAccess(['admin','super_admin'].includes(user?.role)))},[canManageSettings,user?.id]);
 const [open,setOpen]=useState(false),[tab,setTab]=useState('profile'),[busy,setBusy]=useState(false),[msg,setMsg]=useState(''),[err,setErr]=useState('');
 const ref=useRef(null),originalProfile=useRef(null);
 const [otpCode,setOtpCode]=useState(''),[otpSent,setOtpSent]=useState(false);
 const [form,setForm]=useState({full_name:'',phone:'',door_number:'',building_name:'',street_name:'',city:'',state:'',pincode:'',country:'India'});
 const [pw,setPw]=useState({current_password:'',new_password:''});
 const [bodyUnit,setBodyUnit]=useState('cm'),[bodyValues,setBodyValues]=useState({}),[bodyLoaded,setBodyLoaded]=useState(false);
 useEffect(()=>{
  if(!open)return;
  setErr('');setMsg('');setOtpCode('');setOtpSent(false);
  api.get('/profile').then(({data})=>{const snapshot={...data,door_number:data.door_number||data.address_line1||'',building_name:data.building_name||'',street_name:data.street_name||data.address_line2||''};originalProfile.current=snapshot;setForm(v=>({...v,...snapshot}))})
   .catch(e=>setErr(e.response?.data?.detail||'Unable to load profile'));
  if(user?.role==='customer')api.get('/profile/body-measurements').then(({data})=>{setBodyUnit(data.unit||'cm');setBodyValues(data.measurements||{});setBodyLoaded(true)}).catch(e=>setErr(e.response?.data?.detail||'Unable to load body measurements'));
 },[open,user?.role]);
 useEffect(()=>{
  const handler=e=>{if(ref.current&&!ref.current.contains(e.target))setOpen(false)};
  const key=e=>{if(e.key==='Escape')setOpen(false)};
  document.addEventListener('mousedown',handler);document.addEventListener('keydown',key);
  return()=>{document.removeEventListener('mousedown',handler);document.removeEventListener('keydown',key)};
 },[]);
 async function save(e){
  e.preventDefault();setBusy(true);setErr('');setMsg('');
  const payload={full_name:form.full_name,phone:form.phone||null,address_line1:form.door_number||null,address_line2:form.street_name||null,door_number:form.door_number||null,building_name:form.building_name||null,street_name:form.street_name||null,city:form.city||null,state:form.state||null,pincode:form.pincode||null,country:form.country||null};
  const before=originalProfile.current||{};
  const changed=Object.keys(payload).some(key=>(payload[key]??'')!==(before[key]??''));
  if(!changed){setBusy(false);setMsg('No changes made');return}
  try{const {data}=await api.put('/profile',payload);originalProfile.current={...before,...payload};setMsg(data.message||'Account details updated')}
  catch(e){setErr(e.response?.data?.detail||'Unable to save profile')}
  finally{setBusy(false)}
 }
 async function requestPasswordOtp(){
  setBusy(true);setErr('');setMsg('');
  try{const {data}=await api.post('/profile/password/otp',{});setOtpSent(true);if(import.meta.env.DEV&&data.development_code)setOtpCode(data.development_code);setMsg(data.message||'Email verification code sent to your registered email address.')}
  catch(e){setErr(e.response?.data?.detail||'Unable to send email verification code')}
  finally{setBusy(false)}
 }
 async function changePassword(e){
  e.preventDefault();setBusy(true);setErr('');setMsg('');
  try{await api.post('/profile/password',{...pw,code:otpCode});setMsg('Password updated. Please sign in again.');setTimeout(()=>logout(),900)}
  catch(e){setErr(e.response?.data?.detail||'Unable to update password')}
  finally{setBusy(false)}
 }
 const update=(key,value)=>setForm(v=>({...v,[key]:value}));

 const bodyFields=[['height','Height'],['chest_circumference','Chest circumference'],['waist_circumference','Waist circumference'],['hip_circumference','Hip circumference']];
 async function saveBodyMeasurements(e){e.preventDefault();setBusy(true);setErr('');setMsg('');try{const measurements=Object.fromEntries(bodyFields.map(([key])=>[key,bodyValues[key]]).filter(([,value])=>value!==undefined&&value!==''));const {data}=await api.put('/profile/body-measurements',{unit:bodyUnit,measurements});setBodyValues(data.measurements||{});setMsg('Body measurements saved securely to your profile.')}catch(e){setErr(e.response?.data?.detail||'Unable to save body measurements')}finally{setBusy(false)}}
 async function removeBodyMeasurements(){if(!window.confirm('Remove all saved body measurements from your profile?'))return;setBusy(true);try{await api.delete('/profile/body-measurements');setBodyValues({});setMsg('Body measurements removed.')}catch(e){setErr(e.response?.data?.detail||'Unable to remove body measurements')}finally{setBusy(false)}}

 return <div className="profile-menu-wrap" ref={ref}>
  <button className="profile-avatar-trigger" aria-label="Open profile menu" aria-expanded={open} onClick={()=>setOpen(v=>!v)}>
   <span>{(user?.full_name||'U').trim().charAt(0).toUpperCase()}</span><ChevronDown size={14}/>
  </button>
  {open&&<section className="profile-popover" role="dialog" aria-label="User account">
   <header className="profile-popover-head">
    <div className="profile-identity">
     <div className="profile-large-avatar">{(user?.full_name||'U').trim().charAt(0).toUpperCase()}</div>
     <div className="profile-identity-copy"><b>{user?.full_name||'Account'}</b><span>{user?.email}</span></div>
    </div>
    <button className="profile-close" onClick={()=>setOpen(false)} aria-label="Close profile"><X size={17}/></button>
   </header>
   {user?.role==='customer'&&<nav className="profile-marketplace-links" aria-label="Marketplace shortcuts"><a href="/#discover"><ShoppingBag size={16}/> Explore products</a><a href="/my-orders"><Package size={16}/> My orders</a><a href="/my-bookings"><CalendarDays size={16}/> Service bookings</a><a href="/my-activity"><Activity size={16}/> Your activity</a></nav>}
   <nav className="profile-tabs" aria-label="Profile sections">
    <button type="button" className={tab==='profile'?'active':''} onClick={()=>{setTab('profile');setErr('');setMsg('')}}><UserRound size={15}/> Account</button>
    <button type="button" className={tab==='address'?'active':''} onClick={()=>{setTab('address');setErr('');setMsg('')}}><MapPin size={15}/> Address</button>
    {user?.role==='customer'&&<button type="button" className={tab==='measurements'?'active':''} onClick={()=>{setTab('measurements');setErr('');setMsg('')}}>Measurements</button>}
    <button type="button" className={tab==='password'?'active':''} onClick={()=>{setTab('password');setErr('');setMsg('')}}><KeyRound size={15}/> Security</button>
   </nav>
   <div className="profile-popover-body">
    {err&&<div className="alert alert-danger py-2 d-flex align-items-center justify-content-between gap-2" role="alert"><span>{err}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setErr('')}/></div>}
    {msg&&<div className="alert alert-success py-2 d-flex align-items-center justify-content-between gap-2" role="status"><span>{msg}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss message" onClick={()=>setMsg('')}/></div>}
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

    {tab==='measurements'&&<form onSubmit={saveBodyMeasurements}>
     <div className="profile-panel-intro"><b>My Body Measurements</b><span>Save optional measurements for a more consistent virtual try-on experience. These details are private to your account and are not shown to retailers or other customers.</span></div>
     <label>Measurement unit</label><select className="form-select" value={bodyUnit} onChange={e=>setBodyUnit(e.target.value)}><option value="cm">Centimetres (cm)</option><option value="in">Inches (in)</option></select>
     <small className="text-muted d-block mb-2">Optional. Save only the measurements you know; Virtual Try-On also works without them.</small><div className="profile-field-grid profile-measurements-compact">{bodyFields.map(([key,label])=><div key={key}><label>{label}</label><input className="form-control" type="number" min="1" max="300" step="0.1" inputMode="decimal" placeholder={bodyUnit} value={bodyValues[key]??''} onChange={e=>setBodyValues(v=>({...v,[key]:e.target.value}))}/></div>)}</div>
     <button className="profile-save-btn" disabled={busy||!bodyLoaded}><Save size={15}/>{busy?'Saving…':'Save body measurements'}</button>
     <button type="button" className="btn btn-outline-danger w-100 mt-2" disabled={busy||!Object.keys(bodyValues).length} onClick={removeBodyMeasurements}>Remove saved measurements</button>
    </form>}
    {tab==='password'&&<form onSubmit={changePassword}>
     <div className="profile-panel-intro"><b>Account security</b><span>Choose a strong password that you do not use on other services.</span></div>
     <label>Current password</label><input type="password" autoComplete="current-password" className="form-control" required value={pw.current_password} onChange={e=>setPw(v=>({...v,current_password:e.target.value}))}/>
     <label>New password</label><input type="password" autoComplete="new-password" className="form-control" minLength="10" required value={pw.new_password} onChange={e=>setPw(v=>({...v,new_password:e.target.value}))}/>
     <small className="profile-password-hint">Use at least 10 characters. An email OTP is required to authorize this change.</small>
     <button type="button" className="btn btn-outline-primary w-100 mt-3" disabled={busy} onClick={requestPasswordOtp}>{busy?'Sending…':otpSent?'Resend email OTP':'Send email OTP'}</button>
     {otpSent&&<><label>Email verification code</label><input className="form-control" inputMode="numeric" autoComplete="one-time-code" maxLength="6" required value={otpCode} onChange={e=>setOtpCode(e.target.value.replace(/\D/g,'').slice(0,6))} placeholder="Enter 6-digit OTP"/></>}
     <button className="profile-save-btn" disabled={busy||!otpSent||otpCode.length!==6}><KeyRound size={15}/>{busy?'Updating…':'Update password'}</button>
    </form>}
   </div>
   <footer className="profile-popover-footer">
    {settingsAccess&&<button type="button" onClick={()=>{setOpen(false);window.location.href='/storefront-settings'}}><Settings size={15}/> Storefront settings</button>}
    <button type="button" className="profile-signout-btn" onClick={logout}><LogOut size={15}/> Sign out</button>
   </footer>
  </section>}
 </div>
}
