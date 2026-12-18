import {useCallback,useEffect,useState} from 'react';
import {api,useAuth} from './store/auth';
import {Save} from 'lucide-react';

const EMPTY_BRANDING={primary_color:'#2456a6',accent_color:'#65a8e8',logo_url:''};
const EMPTY_HOME={hero_kicker:'THE COLLECTION',hero_title:'',hero_subtitle:'',hero_cta_label:'Explore collection',hero_image_url:'',hero_badge:'NEW',hero_badge_subtitle:'SEASON',show_benefits:true,benefits:['Curated collections','Trusted quality','Easy shopping experience']};
const EMPTY_COMMERCE={cod_enabled:false,shipping_fee:'0'};

export default function StorefrontSettings(){
 const user=useAuth(s=>s.user);
 const [stores,setStores]=useState([]);
 const [selectedSlug,setSelectedSlug]=useState('');
 const [tenant,setTenant]=useState(null);
 const [branding,setBranding]=useState(EMPTY_BRANDING);
 const [home,setHome]=useState(EMPTY_HOME);
 const [commerce,setCommerce]=useState(EMPTY_COMMERCE);
 const [virtualTryOn,setVirtualTryOn]=useState({enabled:false,retailer_enabled:false,available:false});
 const [virtualTryOnBusy,setVirtualTryOnBusy]=useState(false);
 const [serviceOffer,setServiceOffer]=useState({enabled:false,discount_percentage:'10',starts_at:'',ends_at:''});
 const [sellerProfile,setSellerProfile]=useState({legal_name:'',gst_registered:false,gstin:'',state:'',country:'India',bank_account_holder:'',bank_account_number:'',bank_ifsc:'',bank_name:'',bank_account_type:'',bank_account_masked:null,bank_details_configured:false,bank_verified:false});
 const [sellerBusy,setSellerBusy]=useState(false);
 const [listingSubscription,setListingSubscription]=useState(null);
 const [sellerLedger,setSellerLedger]=useState({items:[],payable_total:'0.00'});
 const [subscriptionBusy,setSubscriptionBusy]=useState(false);
 const [storeForm,setStoreForm]=useState({slug:'',display_name:'',custom_domain:'',status:'active'});
 const [busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[message,setMessage]=useState('');

 const isSuperAdmin=user?.role==='super_admin';
 const tenantParams=selectedSlug?{tenant_slug:selectedSlug}:{};

 const loadStores=useCallback(async()=>{
  if(!isSuperAdmin)return;
  const {data}=await api.get('/storefront/admin/tenants');
  const rows=Array.isArray(data.items)?data.items:[];
  setStores(rows);
  if(!selectedSlug&&rows.length)setSelectedSlug(rows[0].slug);
 },[isSuperAdmin,selectedSlug]);

 const load=useCallback(async()=>{
  if(isSuperAdmin&&!selectedSlug){
   try{await loadStores();setLoading(false)}catch(e){setMessage(e.response?.data?.detail||'Unable to load retailer stores');setLoading(false)}
   return;
  }
  setLoading(true);setMessage('');
  try{
   const [t,a,b,vto]=await Promise.all([
    api.get('/storefront/admin/tenant',{params:tenantParams}),
    api.get('/storefront/admin/config',{params:tenantParams}),
    api.get('/storefront/admin/settings',{params:tenantParams}),
    api.get('/storefront/admin/virtual-tryon',{params:tenantParams})
   ]);
   setTenant(t.data);
   setVirtualTryOn(vto.data||{enabled:false,retailer_enabled:false,available:false});
   setStoreForm({slug:t.data.slug||'',display_name:t.data.display_name||'',custom_domain:t.data.custom_domain||'',status:t.data.status||'active'});
   setBranding(v=>({...EMPTY_BRANDING,...a.data.branding}));
   setHome(v=>({...EMPTY_HOME,...a.data.homepage}));
   setCommerce(v=>({...EMPTY_COMMERCE,...b.data}));
   const offer=await api.get('/marketplace/services/offer-defaults',{params:tenantParams});
   setServiceOffer(v=>({...v,...offer.data,starts_at:offer.data.starts_at?new Date(offer.data.starts_at).toISOString().slice(0,16):'',ends_at:offer.data.ends_at?new Date(offer.data.ends_at).toISOString().slice(0,16):''}));
  }catch(e){setMessage(e.response?.data?.detail||'Unable to load tenant storefront settings')}
  finally{setLoading(false)}
 },[isSuperAdmin,selectedSlug,loadStores]);

 useEffect(()=>{load()},[load]);
 useEffect(()=>{if(!tenant?.id)return;let active=true;api.get('/marketplace/seller-profile',{params:tenantParams}).then(({data})=>{if(active)setSellerProfile(v=>({...v,...data,bank_account_holder:'',bank_account_number:'',bank_ifsc:'',bank_name:''}))}).catch(()=>{});return()=>{active=false}},[tenant?.id,selectedSlug]);
 useEffect(()=>{if(!tenant?.id)return;let active=true;Promise.all([
  api.get('/marketplace/seller-profile/subscription',{params:tenantParams}),
  api.get('/marketplace/seller-profile/ledger',{params:tenantParams})
 ]).then(([sub,ledger])=>{if(active){setListingSubscription(sub.data);setSellerLedger(ledger.data||{items:[],payable_total:'0.00'})}}).catch(()=>{});return()=>{active=false}},[tenant?.id,selectedSlug]);


 const field=(label,key,value,setter,type='text')=><label className="d-block mb-3"><span className="d-block small fw-semibold mb-1">{label}</span><input className="form-control" type={type} value={value||''} onChange={e=>setter(v=>({...v,[key]:e.target.value}))}/></label>;

 async function saveRetailerVirtualTryOn(enabled){setVirtualTryOnBusy(true);setMessage('');try{const {data}=await api.put('/storefront/admin/virtual-tryon',{retailer_enabled:enabled},{params:tenantParams});setVirtualTryOn(data);setMessage(enabled?'Virtual Try-On is now enabled for product uploads.':'Virtual Try-On is disabled for new product uploads.')}catch(e){setMessage(e.response?.data?.detail||'Unable to update Virtual Try-On settings.')}finally{setVirtualTryOnBusy(false)}}

 async function saveStore(){
  setBusy(true);setMessage('');
  try{
   const {data}=await api.patch('/storefront/admin/tenant',storeForm,{params:tenantParams});
   setTenant(data);setStoreForm({slug:data.slug,display_name:data.display_name,custom_domain:data.custom_domain||'',status:data.status||'active'});
   if(isSuperAdmin){setSelectedSlug(data.slug);await loadStores()}
   setMessage('Retailer store details saved.');
  }catch(e){setMessage(e.response?.data?.detail||'Unable to save retailer store details')}
  finally{setBusy(false)}
 }


 async function startListingSubscription(){
  setSubscriptionBusy(true);setMessage('');
  try{const {data}=await api.post('/marketplace/seller-profile/subscription/start',{}, {params:tenantParams});
   if(data.checkout_url)window.location.assign(data.checkout_url);
   else setMessage('Subscription created. Complete authorisation in your Razorpay account.');
  }catch(e){setMessage(e.response?.data?.detail||'Unable to start annual listing subscription')}
  finally{setSubscriptionBusy(false)}
 }
 async function cancelListingSubscription(){
  if(!window.confirm('Request cancellation of automatic annual listing renewal?'))return;
  setSubscriptionBusy(true);
  try{const {data}=await api.post('/marketplace/seller-profile/subscription/cancel',{}, {params:tenantParams});setMessage(data.message||'Cancellation request sent');const status=await api.get('/marketplace/seller-profile/subscription',{params:tenantParams});setListingSubscription(status.data)}
  catch(e){setMessage(e.response?.data?.detail||'Unable to cancel listing subscription')}
  finally{setSubscriptionBusy(false)}
 }
 async function setManualBankVerification(verified){
  if(!isSuperAdmin||!selectedSlug)return;
  const note=window.prompt(verified?'Enter the manual bank verification note (e.g. checked original cancelled cheque and bank proof):':'Enter the reason for marking bank verification as pending:');
  if(note===null)return;
  if(note.trim().length<5){setMessage('Please enter a verification note of at least 5 characters.');return}
  setSellerBusy(true);setMessage('');
  try{
   const {data}=await api.post('/marketplace/seller-profile/admin/bank-verification',{verified,note:note.trim()},{params:tenantParams});
   setSellerProfile(v=>({...v,bank_verified:!!data.bank_verified}));
   setMessage(data.message||'Manual bank verification status updated.');
  }catch(e){setMessage(e.response?.data?.detail||'Unable to update manual bank verification status.')}
  finally{setSellerBusy(false)}
 }
 async function saveSellerProfile(){
  setSellerBusy(true);setMessage('');
  try{
   const payload={legal_name:sellerProfile.legal_name,gst_registered:!!sellerProfile.gst_registered,gstin:sellerProfile.gstin,state:sellerProfile.state,country:sellerProfile.country,bank_account_type:sellerProfile.bank_account_type||null};
   if(sellerProfile.bank_account_number||sellerProfile.bank_ifsc||sellerProfile.bank_name||sellerProfile.bank_account_holder){
    Object.assign(payload,{bank_account_holder:sellerProfile.bank_account_holder,bank_account_number:sellerProfile.bank_account_number,bank_ifsc:sellerProfile.bank_ifsc,bank_name:sellerProfile.bank_name,bank_account_type:sellerProfile.bank_account_type});
   }
   const {data}=await api.put('/marketplace/seller-profile',payload,{params:tenantParams});
   setSellerProfile(v=>({...v,...data,bank_account_holder:'',bank_account_number:'',bank_ifsc:'',bank_name:''}));
   setMessage('Seller tax and payout profile saved. Bank details are encrypted and displayed in masked form.');
  }catch(e){setMessage(e.response?.data?.detail||'Unable to save seller tax and payout profile.')}
  finally{setSellerBusy(false)}
 }
 async function saveCheckoutSettings(){setBusy(true);setMessage('');try{const payload={cod_enabled:!!commerce.cod_enabled,shipping_fee:Number(commerce.shipping_fee||0)};if(!Number.isFinite(payload.shipping_fee)||payload.shipping_fee<0)throw new Error('Enter a valid non-negative shipping fee.');await api.put('/storefront/admin/settings',payload,{params:tenantParams});setCommerce(v=>({...v,shipping_fee:payload.shipping_fee.toFixed(2)}));setMessage('Checkout and delivery settings saved successfully.')}catch(e){setMessage(e.response?.data?.detail||e.message||'Unable to save checkout settings.')}finally{setBusy(false)}}
 async function saveStorefront(){
  setBusy(true);setMessage('');
  try{
   await api.put('/storefront/admin/config',{business_branding:branding,homepage_settings:home},{params:tenantParams});
   await api.put('/storefront/admin/settings',commerce,{params:tenantParams});
   await api.put('/marketplace/services/offer-defaults',{...serviceOffer,starts_at:serviceOffer.starts_at?new Date(serviceOffer.starts_at).toISOString():null,ends_at:serviceOffer.ends_at?new Date(serviceOffer.ends_at).toISOString():null},{params:tenantParams});
   setMessage('Storefront, checkout and store-wide service offer settings saved.');
  }catch(e){setMessage(e.response?.data?.detail||'Unable to save storefront settings')}
  finally{setBusy(false)}
 }

 if(loading)return <div className="panel-card">Loading retailer storefront settings…</div>;

 return <div className="content-area">
  <div className="welcome-row">
   <div><h3>Storefront & Homepage</h3><p>Manage the identity, URL and shopping settings for an individual retailer store.</p></div>
   <div className="d-flex flex-wrap gap-2">
    <button className="btn btn-outline-secondary" onClick={()=>{window.location.href='/'}}>← Back to dashboard</button>
    {tenant?.slug&&<a className="btn btn-outline-primary" href={'/shop/'+encodeURIComponent(tenant.slug)} target="_blank" rel="noreferrer">Preview storefront ↗</a>}
   </div>
  </div>
  {message&&<div className="alert alert-info">{message}</div>}
  {isSuperAdmin&&<div className="panel-card mb-3">
   <h5>Choose retailer tenant</h5>
   <select className="form-select" value={selectedSlug} onChange={e=>setSelectedSlug(e.target.value)}>
    {stores.map(store=><option key={store.id} value={store.slug}>{store.name} · /shop/{store.slug}</option>)}
   </select>
   {!stores.length&&<p className="text-muted small mt-2 mb-0">No retailer tenants are registered yet. Create a retailer account first.</p>}
  </div>}
  {tenant&&<div className="panel-card mb-3">
   <div className="d-flex flex-wrap justify-content-between align-items-center gap-3">
    <div><h5 className="mb-1">Virtual Try-On feature</h5><p className="text-muted small mb-0">{virtualTryOn.enabled?'Enabled by Super Admin. You can choose which product images use Virtual Try-On.':'This paid feature has not been activated for your retailer. Contact Super Admin.'}</p></div>
    <button type="button" className={`btn ${virtualTryOn.retailer_enabled?'btn-success':'btn-outline-primary'}`} disabled={!virtualTryOn.enabled||virtualTryOnBusy} onClick={()=>saveRetailerVirtualTryOn(!virtualTryOn.retailer_enabled)}>{virtualTryOnBusy?'Saving…':virtualTryOn.retailer_enabled?'Disable for my store':'Enable for my store'}</button>
   </div>
  </div>}
  {tenant&&<div className="panel-card mb-3">
   <div className="d-flex flex-wrap justify-content-between align-items-start gap-2 mb-3">
    <div><h5 className="mb-1">Retailer store identity</h5><p className="text-muted small mb-0">This tenant has its own public storefront and business configuration.</p></div>
    <span className="badge text-bg-success">{tenant.status}</span>
   </div>
   <div className="row g-3">
    <div className="col-md-4">{field('Store display name','display_name',storeForm.display_name,setStoreForm)}</div>
    <div className="col-md-4">{field('Store URL slug','slug',storeForm.slug,setStoreForm)}</div>
    <div className="col-md-4">{field('Custom domain (optional)','custom_domain',storeForm.custom_domain,setStoreForm,'text')}{isSuperAdmin&&<label className='d-block mb-3'><span className='d-block small fw-semibold mb-1'>Tenant status</span><select className='form-select' value={storeForm.status} onChange={e=>setStoreForm(v=>({...v,status:e.target.value}))}><option value='active'>Active</option><option value='suspended'>Suspended</option></select></label>}</div>
   </div>
   <div className="small text-muted mb-3">
    Store URL: <b>{window.location.origin}/shop/{tenant.slug}</b>
    {tenant.custom_domain&&<span className="d-block">Custom domain: <b>{tenant.custom_domain}</b> · DNS must point to the Menmozhi storefront before it becomes reachable.</span>}
   </div>
   <button className="btn btn-primary" type="button" onClick={saveStore} disabled={busy}>{busy?'Saving…':'Save store identity'}</button>
  </div>}
  {tenant&&<>
   <div className="panel-card mb-3">
    <h5>Marketplace listing subscription</h5>
    <p className="text-muted small">Annual retailer listing: ₹99 + 18% GST (₹17.82) = ₹116.82. Razorpay authorisation enables automatic yearly renewal.</p>
    <div className="d-flex flex-wrap justify-content-between align-items-center gap-3">
     <div><div className="fw-semibold">₹116.82 <small className="text-muted">/ year, including GST</small></div>
      <small className="text-muted">Status: {listingSubscription?.subscription?.status||'Not subscribed'}{listingSubscription?.subscription?.next_charge_at?' · Next charge: '+new Date(listingSubscription.subscription.next_charge_at).toLocaleDateString():''}</small></div>
     <div className="d-flex gap-2">
      {(!listingSubscription?.subscription||!['active','authenticated','created','pending'].includes(listingSubscription.subscription.status))&&<button type="button" className="btn btn-primary" disabled={subscriptionBusy} onClick={startListingSubscription}>{subscriptionBusy?'Please wait…':'Subscribe annually'}</button>}
      
     </div>
    </div>
   </div>
   <div className="panel-card mb-3">
    <div className="d-flex justify-content-between align-items-center"><div><h5 className="mb-1">Marketplace sales & settlements</h5><small className="text-muted">15% platform commission per paid order. Seller payable is order total less platform commission.</small></div><b>₹{sellerLedger.payable_total||'0.00'} payable</b></div>
    <div className="table-responsive mt-3"><table className="table table-sm align-middle"><thead><tr><th>Order</th><th>Order total</th><th>Platform share (15%)</th><th>Seller payable</th><th>Status</th></tr></thead><tbody>
     {(sellerLedger.items||[]).slice(0,10).map(x=><tr key={x.order_id}><td className="text-muted">{x.order_id.slice(0,8)}</td><td>₹{x.gross_amount}</td><td>₹{x.commission}</td><td>₹{x.seller_payable}</td><td>{x.status}</td></tr>)}
     {!(sellerLedger.items||[]).length&&<tr><td colSpan="5" className="text-center text-muted py-3">No paid marketplace orders yet.</td></tr>}
    </tbody></table></div>
   </div>
   <div className="panel-card mb-3">
    <h5>Seller tax & payout profile</h5>
    <p className="text-muted small">Manage legal seller details. Bank account data is encrypted at rest and never returned in full.</p>
    <div className="row g-3">
     <div className="col-md-6"><label className="small fw-semibold">Legal / registered business name</label><input className="form-control" value={sellerProfile.legal_name||''} onChange={e=>setSellerProfile(v=>({...v,legal_name:e.target.value}))}/></div>
     <div className="col-md-6"><label className="small fw-semibold">Seller state</label><input className="form-control" value={sellerProfile.state||''} onChange={e=>setSellerProfile(v=>({...v,state:e.target.value}))} placeholder="Tamil Nadu"/></div>
     <div className="col-md-6"><label className="small fw-semibold">Country</label><input className="form-control" value={sellerProfile.country||'India'} onChange={e=>setSellerProfile(v=>({...v,country:e.target.value}))}/></div>
     <div className="col-md-6 d-flex align-items-end"><div className="form-check form-switch mb-2"><input className="form-check-input" type="checkbox" checked={!!sellerProfile.gst_registered} onChange={e=>setSellerProfile(v=>({...v,gst_registered:e.target.checked,gstin:e.target.checked?v.gstin:''}))}/><label className="form-check-label">GST-registered seller</label></div></div>
     {sellerProfile.gst_registered&&<div className="col-md-6"><label className="small fw-semibold">GSTIN</label><input className="form-control text-uppercase" maxLength="15" value={sellerProfile.gstin||''} onChange={e=>setSellerProfile(v=>({...v,gstin:e.target.value.toUpperCase()}))} placeholder="15-character GSTIN"/></div>}
    </div>
    <hr/><div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2"><div><b>Bank account for seller settlements</b><small className="d-block text-muted">Verification is performed manually by Menmozhi Super Admin after checking seller-submitted bank proof.</small></div><span className={sellerProfile.bank_verified?'badge text-bg-success':'badge text-bg-light'}>{sellerProfile.bank_verified?'Manually verified':'Verification pending'}</span></div>
    {sellerProfile.bank_account_masked&&<small className="d-block text-muted mb-2">Saved account: {sellerProfile.bank_account_masked} · Leave bank fields blank to keep the saved account.</small>}
    <div className="row g-3">
     <div className="col-md-6"><label className="small fw-semibold">Account holder name</label><input className="form-control" value={sellerProfile.bank_account_holder||''} onChange={e=>setSellerProfile(v=>({...v,bank_account_holder:e.target.value}))}/></div>
     <div className="col-md-6"><label className="small fw-semibold">Bank name</label><input className="form-control" value={sellerProfile.bank_name||''} onChange={e=>setSellerProfile(v=>({...v,bank_name:e.target.value}))}/></div>
     <div className="col-md-6"><label className="small fw-semibold">Account type</label><select className="form-select" value={sellerProfile.bank_account_type||''} onChange={e=>setSellerProfile(v=>({...v,bank_account_type:e.target.value}))}><option value="">Choose account type</option><option value="savings">Savings Account</option><option value="current">Current Account</option></select><small className="text-muted">Current accounts require GST registration and a valid GSTIN.</small></div>
     <div className="col-md-6"><label className="small fw-semibold">Account number</label><input className="form-control" inputMode="numeric" autoComplete="off" value={sellerProfile.bank_account_number||''} onChange={e=>setSellerProfile(v=>({...v,bank_account_number:e.target.value}))} placeholder="Enter to add or replace"/></div>
     <div className="col-md-6"><label className="small fw-semibold">IFSC</label><input className="form-control text-uppercase" maxLength="11" value={sellerProfile.bank_ifsc||''} onChange={e=>setSellerProfile(v=>({...v,bank_ifsc:e.target.value.toUpperCase()}))} placeholder="e.g. HDFC0001234"/></div>
    </div>
    <small className="d-block text-muted mt-2">Bank details are stored encrypted. Only the last four account digits are shown after saving. No automatic bank verification or payouts are performed.</small>
    <div className="d-flex flex-wrap gap-2 mt-3"><button className="btn btn-primary" type="button" onClick={saveSellerProfile} disabled={sellerBusy}>{sellerBusy?'Saving…':'Save seller profile'}</button>
    {isSuperAdmin&&sellerProfile.bank_details_configured&&<><button className="btn btn-outline-success" type="button" onClick={()=>setManualBankVerification(true)} disabled={sellerBusy||sellerProfile.bank_verified}>Mark manually verified</button><button className="btn btn-outline-secondary" type="button" onClick={()=>setManualBankVerification(false)} disabled={sellerBusy||!sellerProfile.bank_verified}>Mark verification pending</button></>}</div>
   </div>
   <div className="panel-card mb-3">
    <h5>Store-wide service offer</h5>
    <p className="text-muted small mb-3">Apply a default discount to all services in this retailer store. An active individual service offer always takes priority over this store-wide offer.</p>
    <div className="form-check form-switch mb-3">
     <input className="form-check-input" type="checkbox" id="service-offer-enabled" checked={!!serviceOffer.enabled} onChange={e=>setServiceOffer(v=>({...v,enabled:e.target.checked}))}/>
     <label className="form-check-label" htmlFor="service-offer-enabled">Enable store-wide service offer</label>
    </div>
    <div className="row g-3">
     <div className="col-md-4"><label className="small fw-semibold">Discount percentage (%)</label><input className="form-control" type="number" min="0.01" max="90" step="0.01" value={serviceOffer.discount_percentage||''} onChange={e=>setServiceOffer(v=>({...v,discount_percentage:e.target.value}))}/></div>
     <div className="col-md-4"><label className="small fw-semibold">Starts at (optional)</label><input className="form-control" type="datetime-local" value={serviceOffer.starts_at||''} onChange={e=>setServiceOffer(v=>({...v,starts_at:e.target.value}))}/></div>
     <div className="col-md-4"><label className="small fw-semibold">Ends at (optional)</label><input className="form-control" type="datetime-local" value={serviceOffer.ends_at||''} onChange={e=>setServiceOffer(v=>({...v,ends_at:e.target.value}))}/></div>
    </div>
    <div className="d-flex justify-content-end mt-3"><button className="btn btn-primary" type="button" onClick={async()=>{setBusy(true);setMessage('');try{const payload={...serviceOffer,starts_at:serviceOffer.starts_at?new Date(serviceOffer.starts_at).toISOString():null,ends_at:serviceOffer.ends_at?new Date(serviceOffer.ends_at).toISOString():null};const {data}=await api.put('/marketplace/services/offer-defaults',payload,{params:tenantParams});setServiceOffer(v=>({...v,...data,starts_at:data.starts_at?new Date(data.starts_at).toISOString().slice(0,16):'',ends_at:data.ends_at?new Date(data.ends_at).toISOString().slice(0,16):''}));setMessage('Service offer percentage and duration saved successfully.')}catch(e){setMessage(e.response?.data?.detail||'Unable to save service offer.')}finally{setBusy(false)}}} disabled={busy}>{busy?'Saving…':'Submit service offer'}</button></div>
   </div>
   <div className="panel-card mb-3">
    <h5>Checkout & delivery</h5>
    <div className="form-check form-switch mb-3">
     <input className="form-check-input" type="checkbox" id="cod-enabled" checked={!!commerce.cod_enabled} onChange={e=>setCommerce(v=>({...v,cod_enabled:e.target.checked}))}/>
     <label className="form-check-label" htmlFor="cod-enabled">Enable Cash on Delivery (COD)</label>
    </div>
    <label className="d-block"><span className="d-block small fw-semibold mb-1">Shipping fee (₹)</span><input className="form-control" type="number" min="0" step="0.01" value={commerce.shipping_fee??'0'} onChange={e=>setCommerce(v=>({...v,shipping_fee:e.target.value}))}/></label>
    <small className="text-muted d-block mt-2">These settings apply only to this retailer's customer checkout.</small>
    <div className="d-flex justify-content-end mt-3"><button type="button" className="btn btn-primary" onClick={saveCheckoutSettings} disabled={busy} aria-label="Save checkout and delivery settings" title="Save checkout and delivery settings"><Save size={17} className="me-1"/>{busy?'Saving…':'Save settings'}</button></div>
   </div>
   <div className="row g-3">
    <div className="col-lg-5"><div className="panel-card">
     <h5>Brand identity</h5>
     {field('Logo image URL','logo_url',branding.logo_url,setBranding)}
     {field('Primary colour','primary_color',branding.primary_color,setBranding,'color')}
     {field('Accent colour','accent_color',branding.accent_color,setBranding,'color')}
     <small className="text-muted">Use a publicly accessible HTTPS logo URL. Recommended: transparent PNG or SVG.</small>
    </div></div>
    <div className="col-lg-7"><div className="panel-card">
     <h5>Homepage hero</h5>
     {field('Small heading','hero_kicker',home.hero_kicker,setHome)}
     {field('Main heading','hero_title',home.hero_title,setHome)}
     <label className="d-block mb-3"><span className="d-block small fw-semibold mb-1">Subtitle</span><textarea className="form-control" rows="3" value={home.hero_subtitle||''} onChange={e=>setHome(v=>({...v,hero_subtitle:e.target.value}))}/></label>
     {field('Button label','hero_cta_label',home.hero_cta_label,setHome)}
     {field('Hero banner image URL','hero_image_url',home.hero_image_url,setHome)}
     <div className="form-check mb-3"><input className="form-check-input" type="checkbox" checked={home.show_benefits!==false} onChange={e=>setHome(v=>({...v,show_benefits:e.target.checked}))}/><label className="form-check-label">Show benefits row</label></div>
     <label className="d-block mb-3"><span className="d-block small fw-semibold mb-1">Benefits (one per line)</span><textarea className="form-control" rows="3" value={(home.benefits||[]).join('\n')} onChange={e=>setHome(v=>({...v,benefits:e.target.value.split('\n').map(x=>x.trim()).filter(Boolean)}))}/></label>
     <button className="btn btn-primary" onClick={saveStorefront} disabled={busy}>{busy?'Saving…':'Save storefront settings'}</button>
    </div>
    <div className="panel-card mt-3 storefront-live-preview">
     <div className="d-flex justify-content-between align-items-center mb-3"><div><h5 className="mb-1">Live brand preview</h5><small className="text-muted">Updates as you edit. Save to publish these settings.</small></div><span className="badge rounded-pill text-bg-light">LIVE PREVIEW</span></div>
     <div className="storefront-preview-hero" style={{'--preview-primary':branding.primary_color||'#2456a6','--preview-accent':branding.accent_color||'#65a8e8',backgroundImage:home.hero_image_url?'linear-gradient(90deg,'+(branding.primary_color||'#2456a6')+'dd,'+(branding.primary_color||'#2456a6')+'55),url("'+home.hero_image_url+'")':undefined}}>
      <div className="storefront-preview-brand">{branding.logo_url?<img src={branding.logo_url} alt="Brand logo preview" onError={e=>{e.currentTarget.style.display='none'}}/>:<span className="storefront-preview-monogram">{(home.hero_title||'S').slice(0,1).toUpperCase()}</span>}<b>{home.hero_kicker||'YOUR STORE'}</b></div>
      <span className="storefront-preview-badge">{home.hero_badge||'NEW'}</span><h3>{home.hero_title||'Your collection, beautifully presented'}</h3><p>{home.hero_subtitle||'A short introduction to your latest collection.'}</p><span className="storefront-preview-cta">{home.hero_cta_label||'Explore collection'} →</span>
     </div>
     {home.show_benefits!==false&&<div className="storefront-preview-benefits">{(home.benefits||[]).map((b,i)=><span key={b+'-'+i}>✦ {b}</span>)}</div>}
    </div></div></div>
   </>
  }</div>;
}
