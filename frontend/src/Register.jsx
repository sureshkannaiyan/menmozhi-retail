import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {UserPlus,ShieldCheck,RefreshCw,CheckCircle2,ArrowLeft} from 'lucide-react';

const passwordRules=[
 {label:'8–15 characters',test:value=>value.length>=8&&value.length<=15},
 {label:'One uppercase letter',test:value=>/[A-Z]/.test(value)},
 {label:'One lowercase letter',test:value=>/[a-z]/.test(value)},
 {label:'One number',test:value=>/[0-9]/.test(value)},
 {label:'One special character',test:value=>/[^A-Za-z0-9]/.test(value)}
];

export default function Register(){
 const [form,setForm]=useState({full_name:'',email:'',phone:'',password:'',ai_photo_processing_consent:true,photo_server_storage_consent:true});
 const [confirmPassword,setConfirmPassword]=useState('');
 const [code,setCode]=useState('');
 const [created,setCreated]=useState(false);
 const [alreadyVerified,setAlreadyVerified]=useState(false);
 const [error,setError]=useState('');
 const [message,setMessage]=useState('');
 const [captcha,setCaptcha]=useState(null);
 const [captchaAnswer,setCaptchaAnswer]=useState('');
 const [captchaLoading,setCaptchaLoading]=useState(false);
 const [submitting,setSubmitting]=useState(false);
 const [passwordTouched,setPasswordTouched]=useState(false);
 const [resendSeconds,setResendSeconds]=useState(0);
 const [resending,setResending]=useState(false);
 const passwordValid=passwordRules.every(rule=>rule.test(form.password));

 async function refreshCaptcha(){
  setCaptchaLoading(true);setCaptchaAnswer('');
  try{const {data}=await api.get('/auth/captcha');setCaptcha(data)}
  catch{setError('Unable to load the security check. Please refresh the page.')}
  finally{setCaptchaLoading(false)}
 }
 useEffect(()=>{refreshCaptcha()},[]);
 useEffect(()=>{
  if(resendSeconds<=0)return;
  const timer=window.setTimeout(()=>setResendSeconds(seconds=>Math.max(0,seconds-1)),1000);
  return()=>window.clearTimeout(timer);
 },[resendSeconds]);

 const update=(key,value)=>setForm(current=>({...current,[key]:value}));
 function validateForm(){
  if(!form.full_name.trim())return 'Please enter your full name.';
  if(form.full_name.trim().length<3)return 'Name must contain at least 3 characters.';
  if(!form.email.trim())return 'Please enter your email address.';
  if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim()))return 'Please enter a valid email address.';
  if(!form.phone.trim())return 'Please enter your phone number.';
  const digits=form.phone.replace(/\D/g,'');
  if(!/^[+0-9().\-\s]+$/.test(form.phone.trim())||digits.length<7||digits.length>15)return 'Please enter a valid phone number (7–15 digits).';
  if(!form.password)return 'Please create a password.';
  if(!passwordValid)return 'Password must be 8–15 characters and include an uppercase letter, a lowercase letter, a number and a special character.';
  if(!confirmPassword)return 'Please confirm your password.';
  if(form.password!==confirmPassword)return 'Password and confirm password do not match.';
  if(!captcha?.challenge_id||!captchaAnswer.trim())return 'Please complete the security check.';
  if(!form.ai_photo_processing_consent)return 'Photo-processing permission is required to create an account.';
  if(!form.photo_server_storage_consent)return 'Photo-storage permission is required to create an account.';
  return '';
 }

 async function create(event){
  event.preventDefault();setError('');setMessage('');
  const validationMessage=validateForm();
  if(validationMessage){setError(validationMessage);return}
  setSubmitting(true);
  try{
   const payload={
    ...form,
    full_name:form.full_name.trim(),
    email:form.email.trim().toLowerCase(),
    phone:form.phone.trim(),
    confirm_password:confirmPassword,
    captcha_id:captcha.challenge_id,
    captcha_answer:captchaAnswer.trim()
   };
   const {data}=await api.post('/commerce/register',payload);
   setCreated(true);setAlreadyVerified(false);
   const verification=data.verification||{};
   setResendSeconds(Math.max(0,Number(verification.resend_after_seconds??60)||0));
   setMessage(verification.delivery_status==='failed'
    ?(verification.message||'Your account was created, but the verification email could not be sent. Please use Resend OTP.')
    :verification.development_code
     ?'Development verification code: '+verification.development_code
     :(verification.message||data.message||'Verification code sent. Please check your inbox and spam folder.'));
  }catch(err){
   if(err.response?.status===409){
    setCreated(true);setAlreadyVerified(false);setResendSeconds(0);
    setMessage('An account with this email already exists. Verify it below, or request another code if it is still unverified.');
   }else{
    setError(err.response?.data?.detail||err.message||'Unable to create your account.');
    await refreshCaptcha();
   }
  }finally{setSubmitting(false)}
 }

 async function verify(event){
  event.preventDefault();setError('');setMessage('');
  if(!/^\d{6}$/.test(code)){setError('Enter the six-digit verification code sent to your email.');return}
  try{
   await api.post('/auth/otp/verify',{email:form.email.trim().toLowerCase(),purpose:'verify_email',code});
   setAlreadyVerified(true);
   setMessage('Your email has been verified successfully. You can now sign in.');
  }catch(err){setError(err.response?.data?.detail||'Verification failed. Check the code and try again.')}
 }

 async function resendOtp(){
  if(resendSeconds>0||resending||alreadyVerified)return;
  setError('');setResending(true);
  try{
   const {data}=await api.post('/auth/otp/request',{email:form.email.trim().toLowerCase(),purpose:'verify_email'});
   if(data.already_verified){
    setAlreadyVerified(true);setResendSeconds(0);
    setMessage(data.message||'This account is already verified. Please sign in.');
    return;
   }
   setResendSeconds(Math.max(0,Number(data.resend_after_seconds??60)||0));
   setMessage(data.development_code
    ?'Development verification code: '+data.development_code
    :(data.message||'A new verification code has been sent. Check your inbox and spam folder.'));
  }catch(err){
   const retryAfter=Number(err.response?.headers?.['retry-after']||0);
   if(err.response?.status===429)setResendSeconds(retryAfter>0?retryAfter:60);
   setError(err.response?.data?.detail||'Unable to resend the verification code. Please try again.');
  }finally{setResending(false)}
 }

 return <main className="login-wrap register-wrap">
  <section className="login-card register-card">
   <div className="brand-mark">M</div>
   <span className="register-kicker">MENMOZHI RETAIL</span>
   <h2>{created?'Verify your email':'Create your customer account'}</h2>
   <p>{created?'Enter the six-digit code sent to your email address.':'Create an account to save your cart, manage delivery addresses and track orders.'}</p>
   {error&&<div className="alert alert-danger d-flex align-items-center justify-content-between gap-2" role="alert"><span>{error}</span><button type="button" className="btn-close flex-shrink-0" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
   {message&&<div className="alert alert-info" role="status">{message}</div>}
   {!created?<form className="register-form" onSubmit={create} noValidate>
    <div className="register-fields">
     <input className="form-control register-field register-field-wide" type="text" name="full_name" autoComplete="name" placeholder="Full name (at least 3 characters)" aria-label="Full name" minLength={3} maxLength={160} value={form.full_name} onChange={event=>update('full_name',event.target.value)} required/>
     <input className="form-control register-field" type="email" name="email" autoComplete="email" placeholder="Email address" aria-label="Email address" maxLength={254} value={form.email} onChange={event=>update('email',event.target.value)} required/>
     <input className="form-control register-field" type="tel" name="phone" autoComplete="tel" inputMode="tel" placeholder="Phone number" aria-label="Phone number" maxLength={20} value={form.phone} onChange={event=>update('phone',event.target.value)} required/>
     <div className="register-field-wrap">
      <input className="form-control register-field" type="password" name="new-password" autoComplete="new-password" placeholder="Create password" aria-label="Create password" minLength={8} maxLength={15} value={form.password} onFocus={()=>setPasswordTouched(true)} onChange={event=>update('password',event.target.value)} required/>
      <small className="register-field-hint">Use 8–15 characters with uppercase, lowercase, number and special character.</small>
      {passwordTouched&&form.password.length>0&&<div className="register-password-rules">{passwordRules.map(rule=><span className={rule.test(form.password)?'valid':''} key={rule.label}>{rule.test(form.password)?<CheckCircle2 size={12}/>:<span className="register-rule-dot"/>}{rule.label}</span>)}</div>}
     </div>
     <input className="form-control register-field" type="password" name="confirm-password" autoComplete="new-password" placeholder="Confirm password" aria-label="Confirm password" minLength={8} maxLength={15} value={confirmPassword} onChange={event=>setConfirmPassword(event.target.value)} required/>
    </div>
    <section className="register-captcha-box">
     <div className="register-section-head"><div><b>Security check</b><small>Answer this quick question to continue.</small></div><button type="button" className="btn btn-sm btn-outline-secondary" onClick={refreshCaptcha} disabled={captchaLoading}><RefreshCw size={13}/> Refresh</button></div>
     <div className="register-captcha-row">
      <strong className="register-captcha-question">{captchaLoading?'Loading…':captcha?.question||'Security check unavailable'}</strong>
      <input className="form-control" type="text" inputMode="numeric" autoComplete="off" autoCapitalize="off" spellCheck={false} aria-label="Security check answer" placeholder="Answer" maxLength={8} value={captchaAnswer} onChange={event=>setCaptchaAnswer(event.target.value)} required/>
     </div>
    </section>
    <section className="register-privacy-box">
     <div className="register-section-head"><div><b>Photo privacy permissions</b><small>Required to use the Virtual Try-On service.</small></div><ShieldCheck size={21}/></div>
     <label className="register-consent">
      <input type="checkbox" checked={form.ai_photo_processing_consent} onChange={event=>update('ai_photo_processing_consent',event.target.checked)} required/>
      <span><b>Allow photo processing</b><small>I agree that my selected photo may be securely processed to create my Virtual Try-On preview.</small></span>
     </label>
     <label className="register-consent">
      <input type="checkbox" checked={form.photo_server_storage_consent} onChange={event=>update('photo_server_storage_consent',event.target.checked)} required/>
      <span><b>Allow photo storage</b><small>I agree that my original photo may be retained on the retailer’s server. I can withdraw this permission later in privacy settings.</small></span>
     </label>
    </section>
    <button className="btn btn-primary w-100 register-submit" type="submit" disabled={submitting||captchaLoading||!captcha?.challenge_id}>{submitting?<><RefreshCw size={16} className="spin"/> Creating account…</>:<><UserPlus size={17}/> Create account</>}</button>
   </form>:<form className="register-form" onSubmit={verify} noValidate>
    <input className="form-control register-field" type="text" value={code} onChange={event=>setCode(event.target.value.replace(/\D/g,'').slice(0,6))} maxLength={6} inputMode="numeric" autoComplete="one-time-code" aria-label="Email verification code" placeholder="6-digit email verification code" required/>
    {!alreadyVerified&&<button className="btn btn-primary w-100 register-submit" type="submit" disabled={code.length!==6}><ShieldCheck size={17}/> Verify email</button>}
    {!alreadyVerified&&<div className="register-resend-row"><button type="button" className="btn btn-link" onClick={resendOtp} disabled={resending||resendSeconds>0}>{resending?'Sending OTP…':resendSeconds>0?'Resend OTP in '+resendSeconds+'s':'Resend OTP'}</button><small>{resendSeconds>0?'A new code can be requested when the timer finishes.':'Didn’t receive the email? Check spam, then request a new code.'}</small></div>}
    {alreadyVerified&&<button type="button" className="btn btn-primary w-100 register-submit" onClick={()=>location.href='/login'}>Continue to sign in</button>}
   </form>}
   <button type="button" className="btn btn-link w-100 register-back" onClick={()=>location.href='/login'}><ArrowLeft size={14}/> Back to sign in</button>
  </section>
 </main>;
}
