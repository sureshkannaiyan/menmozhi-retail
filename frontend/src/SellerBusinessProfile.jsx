import {useEffect,useState} from 'react';
import {api} from './store/auth';
import {Building2,Landmark,Save,RefreshCw} from 'lucide-react';

const emptyAddress={name:'',building_no:'',street:'',village_city_town:'',district:'',state:'',country:'India',pin:'',mobile:'',address_line_2:''};

export default function SellerBusinessProfile(){
 const [profile,setProfile]=useState(null);
 const [form,setForm]=useState({legal_name:'',gst_registered:false,gstin:'',bank_account_holder:'',bank_account_number:'',bank_ifsc:'',bank_name:'',bank_account_type:'savings',upi_id:'',office_address:{...emptyAddress}});
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 async function load(){
  setError('');
  try{
   const {data}=await api.get('/marketplace/seller-profile');
   setProfile(data);
   setForm(old=>({...old,legal_name:data.legal_name||'',gst_registered:!!data.gst_registered,gstin:data.gstin||'',bank_account_type:data.bank_account_type||'savings',upi_id:data.upi_id||'',office_address:{...emptyAddress,...(data.office_address||{})}}));
  }catch(e){setError(e.response?.data?.detail||'Unable to load retailer business profile.')}
 }
 useEffect(()=>{load()},[]);
 const change=(key,value)=>setForm(old=>({...old,[key]:value}));
 const changeAddress=(key,value)=>setForm(old=>({...old,office_address:{...old.office_address,[key]:value}}));
 async function save(e){
  e.preventDefault();setBusy(true);setError('');setNotice('');
  try{
   const payload={legal_name:form.legal_name,gst_registered:form.gst_registered,gstin:form.gst_registered?form.gstin.trim().toUpperCase():null,bank_account_type:form.bank_account_type,upi_id:form.upi_id.trim(),office_address:form.office_address};
   if(form.bank_account_number.trim())Object.assign(payload,{bank_account_holder:form.bank_account_holder,bank_account_number:form.bank_account_number,bank_ifsc:form.bank_ifsc,bank_name:form.bank_name});
   const {data}=await api.put('/marketplace/seller-profile',payload);
   setProfile(data);setForm(old=>({...old,bank_account_number:'',bank_account_holder:'',bank_ifsc:'',bank_name:'',upi_id:''}));
   setNotice('Business, bank and office address details saved securely.');
  }catch(e){setError(e.response?.data?.detail||'Unable to save retailer business profile.')}
  finally{setBusy(false)}
 }
 const addressFields=[['name','Office / business name'],['building_no','Building / door number'],['street','Street'],['village_city_town','Village / city / town'],['district','District'],['state','State / UT'],['country','Country'],['pin','PIN code'],['mobile','Office mobile number'],['address_line_2','Address line 2 (optional)']];
 return <section className="panel-card mb-3">
  <div className="panel-heading"><div><h5><Landmark size={18}/> Retailer bank & business details</h5><p>Maintain payout account information, GST details and registered office address.</p></div><button type="button" className="btn btn-outline-primary btn-sm" onClick={load}><RefreshCw size={14}/> Refresh</button></div>
  {error&&<div className="alert alert-danger">{error}</div>}{notice&&<div className="alert alert-success">{notice}</div>}
  <form onSubmit={save}>
   <div className="row g-3">
    <div className="col-md-6"><label className="form-label">Legal / business name</label><input className="form-control" value={form.legal_name} onChange={e=>change('legal_name',e.target.value)} required/></div>
    <div className="col-md-6"><label className="form-label">Account type</label><select className="form-select" value={form.bank_account_type} onChange={e=>{change('bank_account_type',e.target.value);if(e.target.value==='current')change('gst_registered',true)}}><option value="savings">Savings</option><option value="current">Current</option></select></div>
    <div className="col-md-4"><label className="form-label">GST registered?</label><select className="form-select" value={form.gst_registered?'yes':'no'} onChange={e=>change('gst_registered',e.target.value==='yes')}><option value="no">No</option><option value="yes">Yes</option></select></div>
    <div className="col-md-8"><label className="form-label">GSTIN {form.bank_account_type==='current'?'(mandatory for current account)':'(optional for savings account)'}</label><input className="form-control text-uppercase" maxLength={15} value={form.gstin} onChange={e=>change('gstin',e.target.value.toUpperCase())} disabled={!form.gst_registered} required={form.bank_account_type==='current'}/></div>
   </div>
   <hr/><h6><Landmark size={16}/> Bank account</h6>
   {profile?.bank_details_configured&&<div className="alert alert-info py-2">Saved account: {profile.bank_account_masked||'Configured'} · {profile.bank_account_type||'Account type not set'}. For security, the full account number is never displayed. Enter a new number only when changing the account.</div>}
   <div className="row g-3">
    <div className="col-md-6"><label className="form-label">Account holder name</label><input className="form-control" value={form.bank_account_holder} onChange={e=>change('bank_account_holder',e.target.value)} required={!profile?.bank_details_configured}/></div>
    <div className="col-md-6"><label className="form-label">Bank name</label><input className="form-control" value={form.bank_name} onChange={e=>change('bank_name',e.target.value)} required={!profile?.bank_details_configured}/></div>
    <div className="col-md-6"><label className="form-label">Account number</label><input className="form-control" inputMode="numeric" autoComplete="off" value={form.bank_account_number} onChange={e=>change('bank_account_number',e.target.value)} placeholder={profile?.bank_details_configured?'Leave blank to keep saved account':'8–18 digit account number'} required={!profile?.bank_details_configured}/></div>
    <div className="col-md-6"><label className="form-label">IFSC code</label><input className="form-control text-uppercase" maxLength={11} value={form.bank_ifsc} onChange={e=>change('bank_ifsc',e.target.value.toUpperCase())} required={!profile?.bank_details_configured}/></div>
   </div>
   <div className="row g-3 mt-1"><div className="col-md-6"><label className="form-label">UPI ID (optional)</label><input className="form-control" value={form.upi_id} onChange={e=>change('upi_id',e.target.value)} placeholder="name@bank" autoComplete="off"/><small className="text-muted">For retailer settlement records. Customer checkout payments are collected by Menmozhi.</small></div></div>\n   <hr/><h6><Building2 size={16}/> Office address</h6><div className="row g-3">
    {addressFields.map(([key,label])=><div className={key==='address_line_2'?'col-12':'col-md-6'} key={key}><label className="form-label">{label}{key!=='address_line_2'?' *':''}</label><input className="form-control" value={form.office_address[key]||''} onChange={e=>changeAddress(key,e.target.value)} required={key!=='address_line_2'}/></div>)}
   </div>
   <button className="btn btn-primary mt-3" disabled={busy}><Save size={16}/> {busy?'Saving…':'Save business & bank details'}</button>
  </form>
 </section>;
}
