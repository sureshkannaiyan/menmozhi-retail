import {useEffect,useState} from 'react';
import {ArrowLeft,ArrowRight,CheckCircle2,ShieldCheck,Store,ShoppingBag,ChartNoAxesCombined,Headset,Globe2,Sparkles} from 'lucide-react';
import {api} from './store/auth';
import './pricing-page.css';

const periods=[['monthly','Monthly',1],['quarterly','Quarterly',3],['half_yearly','Half-yearly',6],['yearly','Yearly',12]];
const money=n=>'₹'+Number(n||0).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
const benefits=[
 ['Store','Your own digital storefront','Showcase your business and published catalogue online.'],
 ['ShoppingBag','Product catalogue','Manage and present products for customers to discover.'],
 ['ChartNoAxesCombined','Business workspace','Manage orders, business information and retailer activity.'],
 ['Globe2','Marketplace discovery','Make your business discoverable through the Menmozhi marketplace.'],
 ['ShieldCheck','Secure subscription billing','Razorpay-hosted checkout with subscription invoices and payment records.'],
 ['Sparkles','Digital retail tools','Access supported marketplace and virtual try-on experiences.']
];
const icons={Store,ShoppingBag,ChartNoAxesCombined,Globe2,ShieldCheck,Sparkles};
export default function PricingPage(){
 const [plans,setPlans]=useState([]),[period,setPeriod]=useState('monthly'),[loading,setLoading]=useState(true),[error,setError]=useState('');
 useEffect(()=>{let live=true;api.get('/retailer-subscriptions/public-plans').then(r=>{if(live)setPlans(r.data.items||[])}).catch(e=>{if(live)setError(e.response?.data?.detail||'Pricing is temporarily unavailable.')}).finally(()=>{if(live)setLoading(false)});return()=>{live=false}},[]);
 const months=periods.find(p=>p[0]===period)?.[2]||1;
 return <main className="mm-pricing-page">
  <header className="mm-pricing-header"><a className="mm-pricing-brand" href="/"><span className="mm-pricing-mark">M</span><span><b>MENMOZHI</b><small>RETAIL MARKETPLACE</small></span></a><nav><a href="/">Home</a><a href="#plans">Pricing</a><a href="#benefits">Benefits</a></nav><a className="mm-pricing-login" href="/login">Retailer sign in <ArrowRight size={15}/></a></header>
  <section className="mm-pricing-hero"><span className="mm-pricing-kicker">SIMPLE · TRANSPARENT · BUILT FOR GROWTH</span><h1>Grow your business<br/><em>with Menmozhi.</em></h1><p>Choose a subscription that fits your business. Clear pricing, GST shown separately and no hidden annual discount.</p><a className="mm-pricing-primary" href="#plans">View subscription plans <ArrowRight size={16}/></a></section>
  <section className="mm-pricing-plans" id="plans"><div className="mm-pricing-section-title"><span>RETAILER SUBSCRIPTIONS</span><h2>One clear price schedule.</h2><p>Select a billing period to view the subscription fee and total payable.</p></div>
   <div className="mm-period-switch">{periods.map(([key,label])=><button key={key} className={period===key?'active':''} onClick={()=>setPeriod(key)}>{label}</button>)}</div>
   {loading?<p className="mm-pricing-status">Loading current subscription prices…</p>:error?<p className="mm-pricing-status">{error}</p>:<div className="mm-pricing-grid">{plans.filter(p=>p.is_active).map(plan=>{const base=Number(plan[period+'_price']||0),gst=Number((base*Number(plan.gst_rate||18)/100).toFixed(2)),total=Number((base+gst).toFixed(2));return <article className="mm-price-card" key={plan.code}><span className="mm-price-label">{plan.name.toUpperCase()} PLAN</span><h3>{plan.name}</h3><div className="mm-price-main">{money(base)}<small> / {period==='monthly'?'month':period==='quarterly'?'3 months':period==='half_yearly'?'6 months':'year'}</small></div><p className="mm-plan-positioning">{String(plan.code||plan.name).toLowerCase().includes("gold")?"Assisted listing plan":"Self-managed listing plan"}</p><p className="mm-plan-description">{String(plan.code||plan.name).toLowerCase().includes("gold")?"Our team will assist you with listing and presenting your products and services on the Menmozhi marketplace. You can focus on running your business while we help build your online catalogue.":"An individual plan for business owners who prefer to manage their own marketplace presence. Add, publish and update your products and services directly from your retailer dashboard."}</p><div className="mm-price-lines"><div><span>Subscription fee</span><b>{money(base)}</b></div><div><span>GST ({plan.gst_rate}%)</span><b>{money(gst)}</b></div><div className="mm-price-total"><span>Total payable</span><b>{money(total)}</b></div></div><p className="mm-price-effective">Effective base cost: {money(base/months)} / month</p><a href="/login" className="mm-price-cta">Get started <ArrowRight size={15}/></a></article>})}</div>}
   <p className="mm-pricing-tax-note">All prices are in Indian Rupees (INR). GST is calculated at 18% and added to the subscription fee. Final amount is shown before payment.</p>
  </section>
  <section className="mm-pricing-benefits" id="benefits"><div className="mm-pricing-section-title"><span>WHAT YOU GET</span><h2>Tools to run and grow your digital retail presence.</h2><p>Subscription access to the Menmozhi retailer platform and its supported business features.</p></div><div className="mm-benefit-grid">{benefits.map(([icon,title,desc])=>{const Icon=icons[icon];return <article key={title}><span><Icon size={20}/></span><h3>{title}</h3><p>{desc}</p></article>})}</div></section>
  <section className="mm-pricing-faq"><div><span>NEED HELP?</span><h2>Ready to take your store online?</h2><p>Sign in to your retailer account to choose a billing period and complete subscription checkout.</p></div><a href="/login">Continue to sign in <ArrowRight size={16}/></a></section>
  <footer className="mm-pricing-footer"><a href="/">MENMOZHI</a><span>© Menmozhi Technologies Pvt Ltd</span><a href="/#support">Support</a></footer>
 </main>;
}
