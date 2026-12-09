import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {UserPlus,ShieldCheck} from 'lucide-react';
export default function Register(){
 const [form,setForm]=useState({full_name:'',email:'',phone:'',password:'',ai_photo_processing_consent:true,photo_server_storage_consent:true}),[code,setCode]=useState(''),[created,setCreated]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const [captcha,setCaptcha]=useState(null),[captchaAnswer,setCaptchaAnswer]=useState(''),[captchaLoading,setCaptchaLoading]=useState(false);
 const [resendSeconds,setResendSeconds]=useState(0),[resending,setResending]=useState(false);
 async function refreshCaptcha(){setCaptchaLoading(true);setCaptchaAnswer('');try{const {data}=await api.get('/auth/captcha');setCaptcha(data)}catch{setError('Unable to load the built-in security check. Please refresh.')}finally{setCaptchaLoading(false)}}
 useEffect(()=>{refreshCaptcha()},[]);
 useEffect(()=>{
  if(resendSeconds<=0)return;
  const timer=window.setTimeout(()=>setResendSeconds(seconds=>Math.max(0,seconds-1)),1000);
  return()=>window.clearTimeout(timer);
 },[resendSeconds]);
 const update=(k,v)=>setForm(x=>({...x,[k]:v}));
 async function create(e){
  e.preventDefault();setError('');
  try{
   if(!captcha?.challenge_id||!captchaAnswer.trim())throw new Error('Complete the security check.');
   const {data}=await api.post('/commerce/register',{...form,captcha_id:captcha.challenge_id,captcha_answer:captchaAnswer});
   setCreated(true);
   const verification=data.verification||{};
   setResendSeconds(Math.max(0,Number(verification.resend_after_seconds??60)||0));
   setMessage(verification.delivery_status==='failed'
    ?(verification.message||'Your account was created, but the verification email could not be sent. Please use Resend OTP.')
    :verification.development_code
     ?`Development verification code: ${verification.development_code}`
     :(verification.message||data.message||'Verification code sent. Please check your inbox and spam folder.'));
  }catch(e){
   if(e.response?.status===409){
    setCreated(true);setResendSeconds(0);
    setMessage('An account with this email already exists. Enter the verification code if it is unverified, or request a new code below.');
    return;
   }
   setError(e.response?.data?.detail||e.message||'Unable to create account');
   await refreshCaptcha();
  }
 }
 async function verify(e){
  e.preventDefault();setError('');
  try{
   await api.post('/auth/otp/verify',{email:form.email,purpose:'verify_email',code});
   setMessage('Email verified. You can now sign in.');
   setTimeout(()=>location.href='/',900);
  }catch(e){setError(e.response?.data?.detail||'Verification failed')}
 }
 async function resendOtp(){
  if(resendSeconds>0||resending)return;
  setError('');setResending(true);
  try{
   const {data}=await api.post('/auth/otp/request',{email:form.email,purpose:'verify_email'});
   if(data.already_verified){
    setResendSeconds(0);
    setMessage(data.message||'This account is already verified. Please sign in.');
    return;
   }
   setResendSeconds(Math.max(0,Number(data.resend_after_seconds??60)||0));
   setMessage(data.development_code?`Development verification code: ${data.development_code}`:(data.message||'A new verification code has been sent. Check your inbox and spam folder.'));
  }catch(e){
   const retryAfter=Number(e.response?.headers?.['retry-after']||0);
   if(e.response?.status===429)setResendSeconds(retryAfter>0?retryAfter:60);
   setError(e.response?.data?.detail||'Unable to resend the verification code. Please try again.');
  }finally{setResending(false)}
 }
 return <main className="login-wrap"><div className="login-card"><div className="brand-mark">M</div><h2>{created?'Verify your email':'Create your customer account'}</h2><p>{created?'Enter the verification code sent to your email address.':'Register to save your cart, manage addresses and track orders.'}</p>{error&&<div className="alert alert-danger d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}{message&&<div className="alert alert-info">{message}</div>}{!created?<form onSubmit={create}><label>Full name</label><input className="form-control mb-3" required value={form.full_name} onChange={e=>update('full_name',e.target.value)}/><label>Email address</label><input className="form-control mb-3" type="email" required value={form.email} onChange={e=>update('email',e.target.value)}/><label>Phone</label><input className="form-control mb-3" value={form.phone} onChange={e=>update('phone',e.target.value)}/><label>Password</label><input className="form-control mb-3" type="password" minLength="10" required value={form.password} onChange={e=>update('password',e.target.value)}/><div className="register-captcha-box mb-3"><div className="d-flex justify-content-between align-items-center gap-2"><label className="mb-0">Built-in security check</label><button type="button" className="btn btn-sm btn-outline-secondary" onClick={refreshCaptcha} disabled={captchaLoading}>↻ Refresh</button></div><div className="d-flex align-items-center gap-2 mt-2"><strong className="register-captcha-question">{captchaLoading?'Loading…':captcha?.question||'Security check unavailable'}</strong><input className="form-control" type="text" style={{maxWidth:110}} inputMode="numeric" pattern="[0-9]*" autoComplete="off" autoCapitalize="off" spellCheck={false} aria-label="Security check answer" placeholder="Answer" value={captchaAnswer} onChange={e=>setCaptchaAnswer(e.target.value)} required/></div><small className="text-muted">This arithmetic check is verified by Menmozhi's own server. No external CAPTCHA service is used.</small></div><div className="border rounded-3 p-3 mb-3"><strong>Photo privacy and Virtual Try-On permissions</strong><p className="small text-muted mt-2 mb-2">Both permissions are required to create an account and use Virtual Try-On. You can withdraw them later in your privacy settings.</p><div className="form-check mb-2"><input id="photoProcessingConsent" className="form-check-input" type="checkbox" checked={form.ai_photo_processing_consent} onChange={e=>{update('ai_photo_processing_consent',e.target.checked);if(!e.target.checked)update('photo_server_storage_consent',false)}}/><label className="form-check-label" htmlFor="photoProcessingConsent"><strong>Allow photo processing for Virtual Try-On (required)</strong><br/><span className="small">I understand that my selected photo may be securely processed using our own models or third-party models and databases to create my Virtual Try-On preview. Processing providers may handle the image under their applicable privacy and security policies.</span></label></div><div className="form-check"><input id="photoStorageConsent" className="form-check-input" type="checkbox" disabled={!form.ai_photo_processing_consent} checked={form.photo_server_storage_consent} onChange={e=>update('photo_server_storage_consent',e.target.checked)}/><label className="form-check-label" htmlFor="photoStorageConsent"><strong>Allow photo storage on the retailer’s server (required)</strong><br/><span className="small">I separately agree that my original photo may be retained on the retailer’s application server for future use. If not selected, it is deleted from the application server after processing (or after a failed job). Generated previews are stored separately so you can view and download them.</span></label></div><p className="small text-muted mt-2 mb-0">You may withdraw these permissions later. Withdrawal stops future processing; it does not automatically remove copies already processed by service providers or generated previews. Contact the retailer to request deletion of retained originals or generated previews.</p></div><button className="btn btn-primary w-100" disabled={!form.ai_photo_processing_consent||!form.photo_server_storage_consent||!captcha?.challenge_id||!captchaAnswer.trim()||captchaLoading}><UserPlus size={17}/> Create account</button></form>:<form onSubmit={verify}>
 <label>6-digit verification code</label>
 <input className="form-control mb-3" value={code} onChange={e=>setCode(e.target.value)} maxLength="6" minLength="6" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" placeholder="Enter OTP" required/>
 <button className="btn btn-primary w-100" disabled={code.length!==6}><ShieldCheck size={17}/> Verify email</button>
 <div className="text-center mt-3">
  <button type="button" className="btn btn-link" onClick={resendOtp} disabled={resending||resendSeconds>0}>
   {resending?'Sending OTP…':resendSeconds>0?`Resend OTP in ${resendSeconds}s`:'Resend OTP'}
  </button>
  <small className="d-block text-muted">{resendSeconds>0?'You can request another code when the 60-second timer finishes.':'Didn’t receive the email? Check spam, then request a new OTP.'}</small>
 </div>
 </form>}<button className="btn btn-link w-100 mt-3" onClick={()=>location.href='/'}>Back to sign in</button></div></main>
}
