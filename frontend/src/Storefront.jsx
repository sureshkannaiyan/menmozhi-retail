import ProfileMenu from './ProfileMenu';
import {useEffect,useMemo,useRef,useState} from 'react';
import {api,useAuth} from './store/auth';
import {Search,ShoppingBag,Heart,ArrowLeft,Briefcase,CalendarDays,Plus,Minus,ZoomIn,ZoomOut,Store,SlidersHorizontal,Share2,Download,Info,MonitorPlay,ClipboardList,UserRound,ShoppingCart,Zap,Sparkles} from 'lucide-react';
import './storefront.css';
import {productImageUrl} from './utils/productMedia';
import HomePage from './HomePage';
import ProductReviews, {ProductReviewSummary} from './ProductReviews';
const money=(v,c='INR')=>new Intl.NumberFormat('en-IN',{style:'currency',currency:c,maximumFractionDigits:0}).format(Number(v||0));
const image=productImageUrl;
function readStoredList(key){try{const value=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(value)?value:[]}catch{return []}}
export default function Storefront({tenantSlug=null}){
 const token=useAuth(s=>s.token),currentUser=useAuth(s=>s.user); const customerView=!currentUser||currentUser?.role==='customer';
 const storefrontParams={tenant_slug:tenantSlug||undefined};
 const cartStorageKey='menmozhi_shop_cart:'+(tenantSlug||'default');
 const wishlistStorageKey='menmozhi_shop_wishlist:'+(tenantSlug||'default');
 const sharedProductId=useRef(new URLSearchParams(window.location.search).get('product_id')||'');
 const [config,setConfig]=useState({}),[categories,setCategories]=useState([]),[branches,setBranches]=useState([]),[services,setServices]=useState([]),[products,setProducts]=useState([]),[total,setTotal]=useState(0),[page,setPage]=useState(1),[pageSize,setPageSize]=useState(24),[query,setQuery]=useState(''),[category,setCategory]=useState(''),[sort,setSort]=useState('newest'),[branch,setBranch]=useState(''),[stock,setStock]=useState(''),[selected,setSelected]=useState(null),[selectedVariant,setSelectedVariant]=useState(null),[selectedColor,setSelectedColor]=useState(''),[selectedSize,setSelectedSize]=useState(''),[variantPrompt,setVariantPrompt]=useState([]),[activeImage,setActiveImage]=useState(0),[qty,setQty]=useState(1),[quantityConfirm,setQuantityConfirm]=useState(null),[confirmedQuantity,setConfirmedQuantity]=useState(null),[zoom,setZoom]=useState(1),[cart,setCart]=useState(()=>readStoredList(cartStorageKey)),[wishlist,setWishlist]=useState(()=>readStoredList(wishlistStorageKey)),[cartOpen,setCartOpen]=useState(false),[loading,setLoading]=useState(true),[loadingMore,setLoadingMore]=useState(false),[notice,setNotice]=useState(''); const loadMoreRef=useRef(null),detailHistoryActiveRef=useRef(false),productListScrollRef=useRef(0),closeListAtTopRef=useRef(false),loadSequenceRef=useRef(0);
 const configLoadSequenceRef=useRef(0);
 const [contactConsent,setContactConsent]=useState(false),[contactConsentBusy,setContactConsentBusy]=useState(false);
 useEffect(()=>{
  const previousRestoration=window.history.scrollRestoration;
  window.history.scrollRestoration='manual';
  window.scrollTo({top:0,left:0,behavior:'auto'});
  return()=>{window.history.scrollRestoration=previousRestoration};
 },[tenantSlug]);
 useEffect(()=>{
  const requestId=++configLoadSequenceRef.current;
  setConfig({});setCategories([]);setBranches([]);setProducts([]);setTotal(0);
  setSelected(null);setSelectedVariant(null);setSelectedColor('');setSelectedSize('');
  setPage(1);setLoading(true);setNotice('');
  Promise.all([
   api.get('/storefront/config',{params:storefrontParams}),
   api.get('/storefront/categories',{params:storefrontParams}),
   api.get('/storefront/branches',{params:storefrontParams})
  ]).then(([a,b,c])=>{
   if(requestId!==configLoadSequenceRef.current)return;
   setConfig(a.data||{});setCategories(Array.isArray(b.data)?b.data:[]);setBranches(Array.isArray(c.data)?c.data:[]);
  }).catch(e=>{
   if(requestId===configLoadSequenceRef.current)setNotice(e.response?.data?.detail||'Unable to load this retailer storefront. Please check the store URL.');
  }).finally(()=>{if(requestId===configLoadSequenceRef.current)setLoading(false)});
  if(token){
   api.get('/commerce/wishlist',{params:storefrontParams}).then(r=>{
    if(requestId===configLoadSequenceRef.current)setWishlist(Array.isArray(r.data.product_ids)?r.data.product_ids:[]);
   }).catch(()=>{});
  }else setWishlist(readStoredList(wishlistStorageKey));
  return()=>{configLoadSequenceRef.current+=1;loadSequenceRef.current+=1};
 },[token,tenantSlug]);
 useEffect(()=>{let active=true;setServices([]);if(!tenantSlug)return()=>{active=false};api.get('/marketplace/storefront/services',{params:{tenant_slug:tenantSlug}}).then(({data})=>{if(active)setServices(Array.isArray(data.items)?data.items:[])}).catch(()=>{if(active)setServices([])});return()=>{active=false}},[tenantSlug]);
 async function shareProduct(product){try{const {data}=await api.get('/marketplace/share/product/'+product.id);if(navigator.share)await navigator.share({title:data.title,url:data.url});else{await navigator.clipboard.writeText(data.url);setNotice('Product link copied.')}}catch(e){if(e.name!=='AbortError')setNotice(e.response?.data?.detail||'Unable to share this product.')}}
 function downloadProduct(product){const blob=new Blob([JSON.stringify(product,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=(product.sku||product.id)+'.json';a.click();URL.revokeObjectURL(url)}
 async function load(){
  const requestId=++loadSequenceRef.current;
  if(page===1)setLoading(true);else setLoadingMore(true);
  try{
   const {data}=await api.get('/storefront/products',{params:{
    tenant_slug:tenantSlug||undefined,q:query||undefined,category_id:category||undefined,sort,branch_id:branch||undefined,
    stock:stock||undefined,page,page_size:pageSize
   }});
   if(requestId!==loadSequenceRef.current)return;
   setProducts(old=>page===1?data.items:[...old,...data.items.filter(x=>!old.some(y=>y.id===x.id))]);
   setTotal(data.total);
  }catch{
   if(requestId===loadSequenceRef.current)setNotice('Unable to load products. Please check the storefront API.');
  }finally{
   if(requestId===loadSequenceRef.current){setLoading(false);setLoadingMore(false)}
  }
 }
 useEffect(()=>{loadSequenceRef.current+=1;setPage(1);setProducts([]);setLoadingMore(false)},[query,category,sort,branch,stock,pageSize,tenantSlug]);
 useEffect(()=>{const t=setTimeout(load,250);return()=>clearTimeout(t)},[query,category,sort,branch,stock,page,pageSize,tenantSlug]);
 useEffect(()=>{if(!notice)return;const t=setTimeout(()=>setNotice(''),2000);return()=>clearTimeout(t)},[notice]);
 useEffect(()=>{
  const handleProductDetailPopState=()=>{
   if(!detailHistoryActiveRef.current)return;
   detailHistoryActiveRef.current=false;
   setSelected(null);
   const targetY=closeListAtTopRef.current?0:productListScrollRef.current;
   closeListAtTopRef.current=false;
   window.requestAnimationFrame(()=>window.scrollTo({top:targetY,left:0,behavior:'auto'}));
  };
  window.addEventListener('popstate',handleProductDetailPopState);
  return()=>window.removeEventListener('popstate',handleProductDetailPopState);
 },[]);

 useEffect(()=>{const node=loadMoreRef.current;if(!node||loading||loadingMore||products.length>=total)return;const observer=new IntersectionObserver(entries=>{if(entries[0].isIntersecting){setLoadingMore(true);setPage(p=>p+1)}},{rootMargin:'500px'});observer.observe(node);return()=>observer.disconnect()},[loading,loadingMore,products.length,total]);
 useEffect(()=>{
  if(!selected)return;
  const frame=window.requestAnimationFrame(()=>{
   const gallery=document.querySelector('.shop-detail .detail-gallery');
   if(!gallery){window.scrollTo({top:0,left:0,behavior:'auto'});return;}
   const header=document.querySelector('.shop-header');
   const headerHeight=header?.getBoundingClientRect().height||0;
   const targetTop=window.scrollY+gallery.getBoundingClientRect().top-headerHeight-8;
   window.scrollTo({top:Math.max(0,targetTop),left:0,behavior:'auto'});
  });
  return()=>window.cancelAnimationFrame(frame);
 },[selected?.id]);
 useEffect(()=>{localStorage.setItem(cartStorageKey,JSON.stringify(cart))},[cart,cartStorageKey]);useEffect(()=>{localStorage.setItem(wishlistStorageKey,JSON.stringify(wishlist))},[wishlist,wishlistStorageKey]);
 const biz=config.business||{},branding=config.branding||{},home=config.homepage||{},currency=config.currency||'INR';
 const shopBrandName=(biz.display_name||'Retail Showroom').trim();
 const compactShopBrandName=shopBrandName.split(/\s+/)[0]||'Store';
 useEffect(()=>{document.title=`${compactShopBrandName} | Online Store`;let icon=document.querySelector('link[rel=icon]');if(!icon){icon=document.createElement('link');icon.rel='icon';document.head.appendChild(icon)}if(branding.logo_url)icon.href=image(branding.logo_url);},[compactShopBrandName,branding.logo_url]);
 const cartCount=cart.reduce((s,x)=>s+x.quantity,0),cartTotal=cart.reduce((s,x)=>s+Number(x.price)*x.quantity,0);
 const variantOptions=selected?.variants||[];
 const variantValue=(variant,key)=>String(variant?.attributes?.[key]??variant?.attributes?.[key+'_label']??'').trim();
 const hasColorOptions=variantOptions.some(v=>variantValue(v,'color'));
 const hasSizeOptions=variantOptions.some(v=>variantValue(v,'size'));
 const hasVariantOptions=hasColorOptions||hasSizeOptions;
 const detailCanPurchase=!!selected&&(hasVariantOptions?(selectedVariant?Number(selectedVariant.stock??0)>0:variantOptions.some(v=>Number(v.stock??0)>0||v.in_stock===true)):Number(selectedVariant?.stock??selected.stock??0)>0);
 const colourChoices=[...new Set(variantOptions.map(v=>variantValue(v,'color')).filter(Boolean))];
 const sizeChoices=[...new Set(variantOptions.map(v=>variantValue(v,'size')).filter(Boolean))];
 function optionHasStock(kind,value){
  const other=kind==='color'?'size':'color';
  const otherValue=kind==='color'?selectedSize:selectedColor;
  return variantOptions.some(v=>variantValue(v,kind)===String(value)&&(!otherValue||variantValue(v,other)===otherValue)&&(Number(v.stock??0)>0||v.in_stock===true));
 }
 function chooseVariantOption(kind,value){
  const nextColor=kind==='color'?String(value):selectedColor;
  const nextSize=kind==='size'?String(value):selectedSize;
  setSelectedColor(nextColor);setSelectedSize(nextSize);
  const match=variantOptions.find(v=>(!hasColorOptions||variantValue(v,'color')===nextColor)&&(!hasSizeOptions||variantValue(v,'size')===nextSize)&&(Number(v.stock??0)>0||v.in_stock===true));
  if(!match&&hasColorOptions&&hasSizeOptions){
   if(kind==='color')setSelectedSize('');
   else setSelectedColor('');
  }
  setSelectedVariant(match||null);setQty(1);setZoom(1);setVariantPrompt([]);
 }
 function missingVariantSelections(product=selected,color=selectedColor,size=selectedSize){
  const variants=product?.variants||[];
  const needsColor=variants.some(v=>variantValue(v,'color'));
  const needsSize=variants.some(v=>variantValue(v,'size'));
  return [...(needsColor&&!color?['colour']:[]),...(needsSize&&!size?['size']:[])];
 }
 function promptForVariant(product=selected,color=selectedColor,size=selectedSize){
  const missing=missingVariantSelections(product,color,size);
  if(missing.length){setVariantPrompt(missing);window.requestAnimationFrame(()=>document.querySelector(missing.includes('colour')?'.detail-colours':'.detail-sizes')?.scrollIntoView({behavior:'smooth',block:'center'}));}
  return missing.length>0;
 }
 function handleQuantityChange(value){
  const max=Number(selectedVariant?.stock??selected?.stock??99);
  const next=Math.max(1,Math.min(max,Math.trunc(Number(value)||1)));
  setQty(next);setConfirmedQuantity(null);
  if(next>5)setQuantityConfirm({quantity:next,product:null,action:null});else setQuantityConfirm(null);
 }
 function confirmQuantity(){
  const pending=quantityConfirm;if(!pending)return;
  setConfirmedQuantity(pending.quantity);setQuantityConfirm(null);
  if(pending.product&&pending.action==='add')addCart(pending.product,pending.quantity,true);
  else if(pending.product&&pending.action==='buy')buyNow(pending.product,pending.quantity,true);
 }
 function cancelQuantity(){setQty(5);setConfirmedQuantity(5);setQuantityConfirm(null)}

 function closeProductDetails(toTop=false){
  closeListAtTopRef.current=toTop;
  if(detailHistoryActiveRef.current){window.history.back();return;}
  setSelected(null);setSelectedVariant(null);setSelectedColor('');setSelectedSize('');setVariantPrompt([]);
  const targetY=toTop?0:productListScrollRef.current;
  window.requestAnimationFrame(()=>window.scrollTo({top:targetY,left:0,behavior:toTop?'smooth':'auto'}));
 }
 async function allowProviderContact(){
  if(!token||currentUser?.role!=='customer'){setNotice('Sign in with a customer account to manage contact-sharing permission.');return}
  if(!selected?.tenant_id){setNotice('Store details are still loading. Please try again.');return}
  setContactConsentBusy(true);
  try{await api.post('/marketplace/listing-contact-consent',{listing_type:'product',listing_id:selected.id,tenant_id:selected.tenant_id});setContactConsent(true);setNotice('You allowed this retailer to view your contact number after their ₹9 paid unlock.')}
  catch(e){setNotice(e.response?.data?.detail||'Unable to save contact-sharing permission.')}
  finally{setContactConsentBusy(false)}
 }
 async function openProduct(p){
  if(!detailHistoryActiveRef.current&&!selected){
   productListScrollRef.current=window.scrollY;
   const currentState=window.history.state&&typeof window.history.state==='object'?window.history.state:{};
   window.history.pushState({...currentState,__menmozhiStorefrontProductDetail:true},'',window.location.href);
   detailHistoryActiveRef.current=true;
  }
  setQty(1);setZoom(1);setActiveImage(0);setSelectedVariant(null);setSelectedColor('');setSelectedSize('');setVariantPrompt([]);setSelected(p);setContactConsent(false);
  try{
   const {data}=await api.get(`/storefront/products/${p.id}`,{params:{tenant_slug:tenantSlug||undefined,branch_id:branch||undefined}});
   setSelected(data);
   const variants=data.variants||[];
   const hasOptions=variants.some(v=>v.attributes?.color||v.attributes?.color_label||v.attributes?.size||v.attributes?.size_label);
   setSelectedVariant(hasOptions?null:(variants[0]||null));
  }catch{setSelected(p)}
 }
 useEffect(()=>{const id=sharedProductId.current;if(!id)return;sharedProductId.current='';api.get('/storefront/products/'+encodeURIComponent(id),{params:storefrontParams}).then(r=>openProduct(r.data)).catch(()=>setNotice('This shared product is no longer available.'))},[tenantSlug]);
 function requireSignIn(action){if(token&&currentUser)return true;sessionStorage.setItem('menmozhi_marketplace_next',window.location.pathname+window.location.search);setNotice('Please sign in to '+action+'.');window.location.href='/login';return false}
 async function shareStore(){const url=window.location.origin+(tenantSlug?'/shop/'+encodeURIComponent(tenantSlug):'/shop');try{if(navigator.share)await navigator.share({title:shopBrandName+' — Online Store',text:'Explore products at '+shopBrandName,url});else{await navigator.clipboard.writeText(url);setNotice('Store link copied. Share it with your customers.')}}catch(e){if(e.name!=='AbortError')setNotice('Unable to share the store link.')}}
 function addCart(p,n=qty,confirmed=false){if(!requireSignIn('add items to cart'))return;if(selected?.id===p.id&&promptForVariant(p))return;if(Number(n)>5&&!confirmed&&confirmedQuantity!==Number(n)){setQuantityConfirm({quantity:Number(n),product:p,action:'add'});return}const variant=selected?.id===p.id?selectedVariant:null;setCart(old=>{const key=`${p.id}:${variant?.id||'base'}`;const found=old.find(x=>x.key===key);const next=found?old.map(x=>x.key===key?{...x,quantity:x.quantity+n}:x):[...old,{key,id:p.id,variant_id:variant?.id||null,variant_name:variant?.name||'',name:p.name,sku:variant?.sku||p.sku,price:variant?.selling_price||p.selling_price,image:variant?.image_url||p.images?.[0]?.image_url||'',quantity:n}];localStorage.setItem(cartStorageKey,JSON.stringify(next));return next});setNotice(`${p.name} added to cart`);closeProductDetails()}
 function toggleWish(p){if(!requireSignIn('save wishlist items'))return;if(token){api.post(`/commerce/wishlist/${p.id}`,{tenant_slug:tenantSlug}).then(({data})=>setWishlist(old=>data.saved?[...old,p.id]:old.filter(x=>x!==p.id))).catch(()=>setNotice('Please sign in to sync your wishlist.'));return;}setWishlist(old=>old.includes(p.id)?old.filter(x=>x!==p.id):[...old,p.id])}
 function buyNow(p,n=1,confirmed=false){if(!requireSignIn('buy products'))return;
  const hasOptions=p.variants?.some(v=>v.attributes?.color||v.attributes?.color_label||v.attributes?.size||v.attributes?.size_label);
  if(hasOptions&&(selected?.id!==p.id||promptForVariant(p,selectedColor,selectedSize))){if(selected?.id!==p.id){openProduct(p);setVariantPrompt(missingVariantSelections(p,'',''));}return}
  if(Number(n)>5&&!confirmed&&confirmedQuantity!==Number(n)){setQuantityConfirm({quantity:Number(n),product:p,action:'buy'});return}
  const variant=selected?.id===p.id?selectedVariant:null;
  const line={key:`${p.id}:${variant?.id||'base'}`,id:p.id,variant_id:variant?.id||null,variant_name:variant?.name||'',name:p.name,sku:variant?.sku||p.sku,price:variant?.selling_price||p.selling_price,image:variant?.image_url||p.images?.[0]?.image_url||'',quantity:n};
  const current=JSON.parse(localStorage.getItem(cartStorageKey)||'[]');
  const existing=current.find(x=>x.key===line.key);
  const next=existing?current.map(x=>x.key===line.key?{...x,quantity:x.quantity+n}:x):[...current,line];
  localStorage.setItem(cartStorageKey,JSON.stringify(next));
  setCart(next);
  window.location.href='/checkout?tenant='+encodeURIComponent(tenantSlug||'');
 }
 const featured=products.slice(0,4);
 return <div className="shop-shell" style={{'--shop-primary':branding.primary_color||'#2456a6','--shop-accent':branding.accent_color||'#65a8e8'}}>
 <header className="shop-header">
  <button className="shop-brand" aria-label={shopBrandName} title={shopBrandName} onClick={()=>closeProductDetails(true)}>
   {branding.logo_url?<img className="shop-logo-image" src={image(branding.logo_url)} alt={`${shopBrandName} logo`}/>:<span className="shop-logo">{shopBrandName[0]||'M'}</span>}
   <span className="shop-brand-copy"><b className="shop-brand-name-full">{shopBrandName}</b><b className="shop-brand-name-compact">{compactShopBrandName}</b><small>{biz.tagline||'Discover something special'}</small></span>
  </button>
  <div className="shop-search"><Search size={18}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search products, brands and collections" aria-label="Search products, brands and collections"/></div>
  <nav className="shop-actions" aria-label="Store navigation">
   <button className="shop-orders-link shop-share-store" type="button" aria-label="Share store" title="Share store link" onClick={shareStore}><Share2 size={18}/><span>Share store</span></button>
   <button className="shop-orders-link" type="button" aria-label="Home" title="Back to store home" onClick={()=>{if(selected)closeProductDetails(true);else window.scrollTo({top:0,left:0,behavior:'smooth'})}}><Store size={18}/><span>Home</span></button>
   <button className="shop-orders-link" type="button" aria-label="Services" title="Browse services" onClick={()=>window.location.href='/services/'+encodeURIComponent(tenantSlug||'')}><Briefcase size={18}/><span>Services</span></button><button className="shop-kiosk-link" type="button" aria-label="Kiosk Mode" title="Kiosk Mode" onClick={()=>window.location.href=`/kiosk/${encodeURIComponent(tenantSlug||'')}`}><MonitorPlay size={18}/><span>Kiosk Mode</span></button>
   {currentUser?.role==='customer'&&<button className="shop-orders-link" type="button" onClick={()=>window.location.href='/my-bookings'} aria-label="My service bookings" title="My service bookings"><ClipboardList size={18}/><span>Bookings</span></button>}{token?<button className="shop-orders-link" type="button" aria-label="Orders" title="Orders" onClick={()=>window.location.href='/my-orders'}><ClipboardList size={19}/><span>Orders</span></button>:<button className="shop-orders-link" type="button" aria-label="Sign in" title="Sign in" onClick={()=>window.location.href='/login?tenant='+encodeURIComponent(tenantSlug||'')}><UserRound size={19}/><span>Sign in</span></button>}
   <button className="shop-cart-link" type="button" aria-label={`Cart, ${cartCount} items`} title="Cart" onClick={()=>{if(requireSignIn('view your cart'))setCartOpen(true)}}><ShoppingBag size={20}/><span>Cart</span><i>{cartCount}</i></button>
   <button className="shop-wishlist-link" type="button" aria-label={`Wishlist, ${wishlist.length} items`} title="Wishlist" onClick={()=>{if(requireSignIn('view your wishlist'))setNotice(wishlist.length?`${wishlist.length} saved items`:'Your wishlist is empty')}}><Heart size={20}/><span>Wishlist</span><i>{wishlist.length}</i></button>
   {token&&<ProfileMenu/>}
  </nav>
 </header>
 {!selected?<><HomePage business={biz} branding={branding} settings={home} onExplore={()=>document.getElementById('shop-products')?.scrollIntoView({behavior:'smooth'})}/>
 <main id="shop-products" className="shop-main"><div className="shop-section-title"><div><small>SHOP OUR RANGE</small><h2>Explore products</h2><p>{total} products available</p></div><div className="shop-sort"><SlidersHorizontal size={16}/><select value={sort} onChange={e=>setSort(e.target.value)}><option value="newest">Newest first</option><option value="price_low">Price: low to high</option><option value="price_high">Price: high to low</option></select></div></div>
 <div className="shop-toolbar"><div className="shop-categories" role="group" aria-label="Product categories"><button type="button" aria-pressed={!category} className={!category?'active':''} onClick={()=>setCategory('')}><span>All products</span></button>{categories.map(c=><button type="button" key={c.id} aria-pressed={category===c.id} className={category===c.id?'active':''} onClick={()=>setCategory(c.id)}><span>{c.name}</span></button>)}</div><div className="shop-filters"><select value={branch} onChange={e=>setBranch(e.target.value)}><option value="">All branches</option>{branches.map(b=><option key={b.id} value={b.id}>{b.name}{b.city?` · ${b.city}`:''}</option>)}</select><select value={stock} onChange={e=>setStock(e.target.value)}><option value="">Any availability</option><option value="in_stock">In stock</option><option value="out_of_stock">Out of stock</option></select></div></div>
 {notice&&<div className="shop-notice" onClick={()=>setNotice('')}>{notice} <b>×</b></div>}
 {loading?<div className="shop-empty">Loading collection…</div>:products.length?<div className="shop-grid">{products.map(p=><article className="shop-product" key={p.id}><div className="product-photo" onClick={()=>openProduct(p)}>{p.images?.[0]?.image_url?<img src={image(p.images[0].image_url)} alt={p.name}/>:<div className="no-photo">{p.name?.[0]}</div>}<div className="product-photo-actions" aria-label={`Product actions for ${p.name}`}><button type="button" className="wish-btn" onClick={e=>{e.stopPropagation();shareProduct(p)}} aria-label="Share product" title="Share product"><Share2 size={16}/></button><button type="button" className="wish-btn" onClick={e=>{e.stopPropagation();downloadProduct(p)}} aria-label="Download product details" title="Download product details"><Download size={16}/></button><button type="button" className={`wish-btn ${wishlist.includes(p.id)?'saved':''}`} onClick={e=>{e.stopPropagation();toggleWish(p)}} aria-label="Save to wishlist" title="Add to wishlist"><Heart size={17} fill={wishlist.includes(p.id)?'currentColor':'none'}/></button></div><span className={`stock-tag ${p.in_stock?'available':'unavailable'}`}>{p.in_stock?(customerView?'In stock':`In stock · ${p.stock}`):'Out of stock'}</span></div><div className="product-meta"><small>{p.brand||'COLLECTION'}</small><h3 onClick={()=>openProduct(p)}>{p.name}</h3><div className="product-price">{money(p.selling_price,currency)}{Number(p.mrp)>Number(p.selling_price)&&<del>{money(p.mrp,currency)}</del>}</div><div className="product-card-details"><button type="button" className="product-details-link" onClick={e=>{e.preventDefault();e.stopPropagation();openProduct(p)}}>View details <ArrowLeft size={14}/></button></div><div className={`product-card-actions ${p.vto_eligible?'has-tryon':'without-tryon'}`} aria-label={`Actions for ${p.name}`}><button type="button" className="product-icon-action cart" disabled={!p.in_stock} onClick={e=>{e.preventDefault();e.stopPropagation();if(p.variants?.some(v=>v.attributes?.color||v.attributes?.color_label||v.attributes?.size||v.attributes?.size_label))openProduct(p);else addCart(p,1)}} aria-label={!p.in_stock?'Out of stock':p.variants?.some(v=>v.attributes?.color||v.attributes?.color_label)?'Choose colour':'Add to cart'} title={!p.in_stock?'Out of stock':p.variants?.some(v=>v.attributes?.color||v.attributes?.color_label)?'Choose colour':'Add to cart'}><ShoppingCart size={18}/></button><button type="button" className="product-icon-action buy" disabled={!p.in_stock} onClick={e=>{e.preventDefault();e.stopPropagation();buyNow(p)}} aria-label="Buy now" title="Buy now"><Zap size={18}/></button>{p.vto_eligible&&<button className="product-icon-action tryon" type="button" onClick={e=>{e.preventDefault();e.stopPropagation();if(requireSignIn('use Virtual Try-On'))window.location.href="/try-on?product_id="+encodeURIComponent(p.id)+"&tenant="+encodeURIComponent(tenantSlug||"")}} aria-label="Try on" title="Try on"><Sparkles size={18}/></button>}</div></div></article>)}</div>:<div className="shop-empty"><h3>No products found</h3><p>Try another search or clear your filters.</p><button onClick={()=>{setQuery('');setCategory('');setStock('');setBranch('')}}>Clear filters</button></div>}
 {total>0&&<div ref={loadMoreRef} className="shop-load-more" aria-live="polite">{loadingMore?'Loading more products…':products.length<total?'Scroll to load more products':'You have reached the end of the collection'}</div>}
 {services.length>0&&<section className="shop-services-section" aria-labelledby="shop-services-title"><div className="shop-section-title"><div><small>MORE FROM THIS RETAILER</small><h2 id="shop-services-title">Services</h2><p>{services.length} services available</p></div><a className="shop-services-all" href={'/services/'+encodeURIComponent(tenantSlug)}>View all services <ArrowLeft size={15}/></a></div><div className="shop-services-grid">{services.slice(0,6).map(item=><article className="shop-service-card" key={item.id}>{item.images?.[0]&&<img src={image(item.images[0])} alt={item.name}/>}<div className="shop-service-card-body"><small>{String(item.service_type||'SERVICE').replaceAll('_',' ')}</small><h3>{item.name}</h3><p>{item.description||'Contact the provider for service details.'}</p><div className="shop-service-price">{item.price?money(item.price,item.currency||currency):'Price on request'}{item.duration_minutes?` · ${item.duration_minutes} min`:''}</div><a href={'/services/'+encodeURIComponent(tenantSlug)+'/'+encodeURIComponent(item.slug)}>View &amp; book <CalendarDays size={15}/></a></div></article>)}</div></section>}
 </main><footer className="shop-footer"><b>{compactShopBrandName}</b><span>{biz.phone||''} {biz.email?`· ${biz.email}`:''}</span><small>Powered by Menmozhi Technologies</small></footer></>:<main className="shop-detail"><button type="button" className="back-shop back-shop-floating" aria-label="Back to collections" title="Back to collections" onClick={()=>closeProductDetails()}><ArrowLeft size={19}/></button><div className="detail-grid"><div className="detail-gallery"><div className="detail-image">{(selectedVariant?.image_url||selected.images?.[activeImage]?.image_url||selected.images?.[0]?.image_url)?<img style={{transform:`scale(${zoom})`}} src={image(selectedVariant?.image_url||selected.images?.[activeImage]?.image_url||selected.images?.[0]?.image_url)} alt={selected.name}/>:<div className="no-photo">{selected.name?.[0]}</div>}<div className="zoom-tools"><button onClick={()=>setZoom(z=>Math.min(2.5,z+.2))}><ZoomIn/></button><button onClick={()=>setZoom(z=>Math.max(1,z-.2))}><ZoomOut/></button></div></div><div className="detail-thumbs">{selected.images?.map((im,i)=><button type="button" className={activeImage===i?'active':''} key={im.id||i} onClick={()=>setActiveImage(i)}><img src={image(im.image_url)} alt={im.alt_text||selected.name}/></button>)}</div></div><div className="detail-info"><small>{selected.brand||'COLLECTION'}</small><h1>{selected.name}</h1><div className="detail-sku"><span>SKU</span><b>{selectedVariant?.sku||selected.sku||'—'}</b></div><div className="detail-price">{money(selectedVariant?.selling_price||selected.selling_price,currency)} {Number(selected.mrp)>Number(selected.selling_price)&&<del>{money(selected.mrp,currency)}</del>}</div><ProductReviewSummary productId={selected.id} onClick={()=>document.getElementById('product-reviews')?.scrollIntoView({behavior:'smooth',block:'start'})}/><p className={`detail-stock ${((selectedVariant?.stock??selected.stock)>0)?'text-success':'text-danger'}`}>{(selectedVariant?.stock??selected.stock)>0?(customerView?'In stock':`In stock · ${selectedVariant?.stock??selected.stock} available`):'Out of stock'}</p><p className="detail-description">{selected.description||'A carefully selected piece from our collection.'}</p>{(selectedVariant?.attributes?.garment_measurements||selected.attributes?.garment_measurements)&&<section className="garment-measurements"><h3>Garment measurements</h3><small>All measurements are in {(selectedVariant?.attributes?.garment_measurements||selected.attributes.garment_measurements).unit||'cm'}.</small><div className="garment-measurements-grid">{[['chest','Chest'],['waist','Waist'],['hip','Hip'],['garment_length','Garment length'],['sleeve_length','Sleeve length'],['sleeve_circumference','Sleeve circumference'],['trouser_length','Trouser length'],['thigh_width','Thigh width'],['leg_opening','Leg opening']].filter(([key])=>{const measurements=selectedVariant?.attributes?.garment_measurements||selected.attributes?.garment_measurements||{};return measurements[key]!==undefined&&measurements[key]!==''}).map(([key,label])=><span key={key}><small>{label}</small><b>{selected.attributes.garment_measurements[key]} {selected.attributes.garment_measurements.unit||'cm'}</b></span>)}</div></section>}{hasColorOptions&&<div className={`detail-colours ${!selectedColor?'option-required':''}`}><b>Choose colour</b><div className="colour-options">{colourChoices.map(colour=>{const available=optionHasStock('color',colour);return <button type="button" key={colour} disabled={!available} title={available?colour:colour+' out of stock'} className={(selectedColor===colour?'selected':'')} onClick={()=>chooseVariantOption('color',colour)}>{colour}</button>})}</div></div>}{hasSizeOptions&&<div className={`detail-sizes ${!selectedSize?'option-required':''}`}><b>Choose size</b><div className="size-choice-list">{sizeChoices.map(size=>{const available=optionHasStock('size',size);return <button type="button" key={size} disabled={!available} title={available?size:size+' out of stock'} className={(selectedSize===size?'selected':'')} onClick={()=>chooseVariantOption('size',size)}>{size}</button>})}</div></div>}{Object.entries(selected.attributes||{}).filter(([k])=>k!=='garment_measurements').length>0&&<div className="detail-attributes">{Object.entries(selected.attributes).filter(([k])=>k!=='garment_measurements').map(([k,v])=><span key={k}><b>{k}</b> {String(v)}</span>)}</div>}<div className="detail-quantity"><span>Quantity</span><div><button type="button" aria-label="Decrease quantity" onClick={()=>handleQuantityChange(qty-1)}><Minus size={15}/></button><input type="number" min="1" step="1" max={selectedVariant?.stock??selected.stock??99} value={qty} onChange={e=>handleQuantityChange(e.target.value)}/><button type="button" aria-label="Increase quantity" onClick={()=>handleQuantityChange(qty+1)}><Plus size={15}/></button></div></div><button className="detail-add" onClick={()=>addCart(selected,qty)} disabled={!detailCanPurchase}><ShoppingCart size={17}/> Add to cart · {money(Number(selectedVariant?.selling_price||selected.selling_price)*qty,currency)}</button><button className="detail-buy-now" disabled={!detailCanPurchase} onClick={()=>buyNow(selected,qty)}><Zap size={17} fill="currentColor"/> Buy now</button><button className="detail-wish" onClick={()=>toggleWish(selected)}><Heart size={17} fill={wishlist.includes(selected.id)?'currentColor':'none'}/> {wishlist.includes(selected.id)?'Saved to wishlist':'Add to wishlist'}</button>{selected.vto_eligible&&<button className="detail-tryon" onClick={()=>{window.location.href=`/try-on?product_id=${encodeURIComponent(selected.id)}&tenant=${encodeURIComponent(tenantSlug||'')}`}}><Sparkles size={17}/> <span className="detail-tryon-label">Virtual Try-On</span><span className="detail-tryon-arrow">↗</span></button>}{token&&currentUser?.role==='customer'&&<div className="detail-contact-consent"><button type="button" className="btn btn-sm btn-outline-primary" onClick={allowProviderContact} disabled={contactConsentBusy||contactConsent}>{contactConsentBusy?'Saving…':contactConsent?'Contact sharing enabled':'Allow retailer to view my contact'}</button><small>{contactConsent?'This retailer can reveal your number only after a ₹9 payment.':'Optional: the retailer can reveal your profile phone number only after you opt in and the retailer pays ₹9.'}</small></div>}<div className="detail-note">Prices and availability are confirmed again during checkout.</div><ProductReviews productId={selected.id}/></div></div><div className="mobile-detail-actions" role="group" aria-label="Quick product actions">
 <button type="button" className="mobile-detail-add" disabled={!detailCanPurchase} onClick={()=>addCart(selected,qty)}><span className="mobile-action-icon mobile-add-icon"><ShoppingCart size={20}/></span><span className="mobile-action-label">{Number(selectedVariant?.stock??selected.stock)<=0?'Out of stock':hasVariantOptions&&!selectedVariant?'Choose options':'Add to cart'}</span></button>
 <button type="button" className="mobile-detail-buy" disabled={!detailCanPurchase} onClick={()=>buyNow(selected,qty)}><span className="mobile-action-icon mobile-buy-icon"><Zap size={20} fill="currentColor"/></span><span className="mobile-action-label">Buy now</span></button>
 <button type="button" className="mobile-detail-wish" aria-label={wishlist.includes(selected.id)?'Remove from wishlist':'Add to wishlist'} aria-pressed={wishlist.includes(selected.id)} onClick={()=>toggleWish(selected)}><Heart size={19} fill={wishlist.includes(selected.id)?'currentColor':'none'}/></button>
 </div></main>}
 {variantPrompt.length>0&&<div className="quantity-confirm-backdrop" role="alertdialog" aria-modal="true" aria-labelledby="variant-required-title"><section className="quantity-confirm-dialog"><span className="quantity-confirm-icon"><ShoppingBag size={22}/></span><h3 id="variant-required-title">Choose product options</h3><p>Please select {variantPrompt.length===2?'a colour and size':`a ${variantPrompt[0]}`} to continue.</p><div><button type="button" className="quantity-confirm-accept" onClick={()=>setVariantPrompt([])}>Got it</button></div></section></div>}{quantityConfirm&&<div className="quantity-confirm-backdrop" role="alertdialog" aria-modal="true" aria-labelledby="quantity-confirm-title"><section className="quantity-confirm-dialog"><span className="quantity-confirm-icon"><ShoppingBag size={22}/></span><h3 id="quantity-confirm-title">Confirm quantity</h3><p>You have entered {quantityConfirm.quantity} quantity. Click here to confirm.</p><div><button type="button" className="quantity-confirm-cancel" onClick={cancelQuantity}>Go back</button><button type="button" className="quantity-confirm-accept" onClick={confirmQuantity}>Confirm quantity</button></div></section></div>}{cartOpen&&<div className="cart-backdrop" onClick={()=>setCartOpen(false)}><aside className="cart-drawer" onClick={e=>e.stopPropagation()}><div className="cart-head"><h3>Your bag ({cartCount})</h3><button onClick={()=>setCartOpen(false)}>×</button></div>{cart.length?cart.map(x=><div className="cart-line" key={x.key||x.id}>{x.image?<img src={image(x.image)}/>:<div className="cart-placeholder"/>}<div><b>{x.name}</b>{x.variant_name&&<small className="d-block">Colour: {x.variant_name}</small>}<small>{money(x.price,currency)}</small><div className="cart-qty"><button onClick={()=>setCart(old=>old.map(y=>(y.key||y.id)===(x.key||x.id)?{...y,quantity:Math.max(1,y.quantity-1)}:y))}>−</button>{x.quantity}<button onClick={()=>setCart(old=>old.map(y=>(y.key||y.id)===(x.key||x.id)?{...y,quantity:y.quantity+1}:y))}>+</button><button className="remove-line" onClick={()=>setCart(old=>old.filter(y=>(y.key||y.id)!==(x.key||x.id)))}>Remove</button></div></div></div>):<div className="shop-empty">Your bag is empty.</div>}<div className="cart-total"><span>Subtotal</span><b>{money(cartTotal,currency)}</b></div><button className="detail-add" disabled={!cart.length} onClick={()=>{window.location.href='/checkout?tenant='+encodeURIComponent(tenantSlug||'')}}>Continue to checkout</button></aside></div>}
 </div>
}
