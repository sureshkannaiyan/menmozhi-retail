import React from 'react';

const HOME_IMAGES='https://trygold.shop/static/img/home/';
const CATEGORY_FALLBACKS=[
 {image:HOME_IMAGES+'jewellery-category.webp',alt:'Jewellery collection',tag:'01 · COLLECTION',title:'Make every moment shine.'},
 {image:HOME_IMAGES+'fashion-category.webp',alt:'Fashion collection',tag:'02 · STYLE',title:'Wear your confidence.'},
 {image:HOME_IMAGES+'beauty-category.webp',alt:'Beauty collection',tag:'03 · BEAUTY',title:'Your beauty, your rules.'},
 {image:HOME_IMAGES+'accessories-category.webp',alt:'Accessories collection',tag:'04 · DETAILS',title:'Complete the look.'}
];
const EDITORIALS=[
 {image:HOME_IMAGES+'jewellery-gift-new.webp',alt:'A gift edit',kicker:'THE GIFTING EDIT',title:'Find something worth remembering.',link:'Explore the collection'},
 {image:HOME_IMAGES+'bridal-fashion.webp',alt:'Occasion and celebration wear',kicker:'OCCASION STYLE',title:'Make every celebration yours.',link:'Explore the edit'},
 {image:HOME_IMAGES+'beauty-stilllife.webp',alt:'Beauty and everyday essentials',kicker:'EVERYDAY FAVOURITES',title:'Little details. A lot of confidence.',link:'Discover more'}
];
const productImage=product=>product?.images?.find(item=>item?.is_primary)?.image_url||product?.images?.[0]?.image_url||'';
const absoluteImage=url=>url?(url.startsWith('http')?url:`${window.location.origin}${url}`):'';

function categoryCopy(name,index){
 const value=String(name||'').toLowerCase();
 if(/jewel|gold|silver|diamond/.test(value))return {tag:'JEWELLERY',title:'Make every moment shine.'};
 if(/fashion|cloth|saree|wear|apparel/.test(value))return {tag:'FASHION',title:'Wear your confidence.'};
 if(/beauty|skin|makeup|personal care/.test(value))return {tag:'BEAUTY',title:'Your beauty, your rules.'};
 if(/accessor|bag|footwear|shoe/.test(value))return {tag:'ACCESSORIES',title:'Complete the look.'};
 return {tag:`COLLECTION 0${index+1}`,title:`Explore ${name||'the collection'}.`};
}

export default function HomePage({business={},branding={},settings={},categories=[],products=[],currency='INR',onExplore,onTryOn,onCategorySelect,onProductSelect,onRetailerLogin}){
 const title=settings.hero_title||'Discover your style. Try it before you buy.';
 const subtitle=settings.hero_subtitle||business.tagline||'Explore products from trusted retailers, find the pieces you love and preview selected looks virtually.';
 const heroImage=settings.hero_image_url||settings.banner_image_url||HOME_IMAGES+'hero-master.webp';
 const benefits=Array.isArray(settings.benefits)&&settings.benefits.length?settings.benefits:['Curated retail collections','Trusted retailers','Virtual Try-On','Secure shopping'];
 const activeCategories=(categories||[]).filter(category=>category?.is_active!==false&&!category?.parent_id).slice(0,4);
 const categoriesToShow=activeCategories.length?activeCategories:[
  {id:'',name:'Jewellery'},{id:'',name:'Fashion'},{id:'',name:'Beauty'},{id:'',name:'Accessories'}
 ];
 const featured=(products||[]).filter(item=>item?.is_active!==false).slice(0,4);
 const money=value=>new Intl.NumberFormat('en-IN',{style:'currency',currency:currency||'INR',maximumFractionDigits:0}).format(Number(value||0));
 function selectCategory(event,id){event.preventDefault();if(id&&onCategorySelect)onCategorySelect(id);else if(onExplore)onExplore()}
 function categoryImage(category,index){
  const matching=products.find(product=>product.category_id===category.id&&productImage(product));
  return absoluteImage(productImage(matching))||CATEGORY_FALLBACKS[index%CATEGORY_FALLBACKS.length].image;
 }
 const retailerName=business.display_name||'Menmozhi Retail Marketplace';
 return <>
  <section className="v2-hero">
   <div className="v2-hero-bg"><img src={absoluteImage(heroImage)} alt={`${retailerName} shopping collections`} fetchPriority="high"/></div>
   <div className="v2-hero-shade"/>
   <div className="v2-hero-content">
    <span className="v2-kicker">{settings.hero_kicker||'DISCOVER · TRY · SHOP'}</span>
    <h1>{title.includes('Try it before you buy')?<>Discover your style.<br/><em>Try it before you buy.</em></>:title}</h1>
    <p>{subtitle}</p>
    <div className="v2-actions">
     <button type="button" className="v2-btn v2-btn-gold" onClick={onTryOn}>✧ Try Virtual Try-On</button>
     <button type="button" className="v2-btn v2-btn-glass" onClick={onExplore}>▣ Explore Products</button>
    </div>
   </div>
   {settings.show_benefits!==false&&<div className="v2-hero-benefits">
    {benefits.slice(0,4).map((benefit,index)=><span key={`${index}-${benefit}`}>{['◇','♧','✧','♡'][index]} <b>{benefit}</b><small>{['Discover new collections','Shop from trusted stores','Preview selected products','Simple and secure checkout'][index]}</small></span>)}
   </div>}
  </section>

  <section className="v2-categories wrap">
   <div className="v2-heading"><span>EXPLORE YOUR WORLD</span><h2>Shop by category</h2><p>Fresh finds for every mood, moment and occasion.</p></div>
   <div className="v2-category-grid">
    {categoriesToShow.map((category,index)=>{
     const copy=categoryCopy(category.name,index);
     const fallback=CATEGORY_FALLBACKS[index%CATEGORY_FALLBACKS.length];
     return <a className={`v2-cat cat-${index+1}`} href="#shop-products" key={category.id||category.name} onClick={event=>selectCategory(event,category.id)}>
      <img src={categoryImage(category,index)} alt={category.name||fallback.alt} loading="lazy"/>
      <div><small>{String(index+1).padStart(2,'0')} · {copy.tag}</small><h3>{copy.title}</h3><b>Shop {category.name} ↗</b></div>
     </a>
    })}
   </div>
  </section>

  <section className="v2-tryon">
   <div className="v2-tryon-image"><img src={HOME_IMAGES+'virtual-tryon-new.webp'} alt="Preview your selected look virtually" loading="lazy"/></div>
   <div className="v2-tryon-copy"><span className="v2-kicker">A NEW WAY TO DISCOVER YOUR STYLE</span><h2>Love the look.<br/><em>Before you buy.</em></h2><p>Choose a supported product, use your camera or upload a photo and preview how it could look on you. Explore styles with more confidence.</p><button type="button" className="v2-btn v2-btn-gold" onClick={onTryOn}>Start Virtual Try-On ↗</button></div>
  </section>

  <section className="v2-how wrap">
   <div className="v2-heading"><span>SHOP WITH CONFIDENCE</span><h2>How Virtual Try-On works</h2></div>
   <div className="v2-steps">
    <article><i>01</i><b>◎</b><h3>Open the camera</h3><p>Use your webcam or upload a clear photo.</p></article>
    <article><i>02</i><b>▦</b><h3>Choose a product</h3><p>Explore the collection and select a supported item.</p></article>
    <article><i>03</i><b>✧</b><h3>Preview your look</h3><p>See a generated preview before making a decision.</p></article>
    <article><i>04</i><b>♡</b><h3>Shop your favourites</h3><p>Save products, add to cart and check out securely.</p></article>
   </div>
  </section>

  <section className="v2-editorials wrap">
   {EDITORIALS.map((item,index)=><a href="#shop-products" key={item.kicker} onClick={event=>selectCategory(event,activeCategories[index]?.id)}>
    <img src={item.image} alt={item.alt} loading="lazy"/>
    <span><small>{item.kicker}</small><b>{item.title}</b><i>{item.link} ↗</i></span>
   </a>)}
  </section>

  <section className="v2-people-feature wrap">
   <div className="v2-people-copy"><span className="v2-kicker">STYLE FOR EVERYONE</span><h2>Find your look.<br/><em>Make it yours.</em></h2><p>Explore everyday essentials, occasion wear and statement pieces from retailers in one convenient marketplace.</p><button type="button" className="v2-btn v2-btn-gold" onClick={onExplore}>Explore the collection ↗</button></div>
   <img src={HOME_IMAGES+'auth-fashion-people.webp'} alt="Fashion inspiration for everyone" loading="lazy"/>
  </section>

  {featured.length>0&&<section className="v2-home-trending wrap">
   <div className="v2-home-section-head"><div><span className="v2-kicker">CURATED FOR YOU</span><h2>Trending products</h2><p>Discover pieces from the latest retail collections.</p></div><button type="button" onClick={onExplore}>View all products ↗</button></div>
   <div className="v2-home-product-grid">
    {featured.map(product=><article className="v2-home-product-card" key={product.id}>
     <button type="button" className="v2-home-product-image" onClick={()=>onProductSelect?.(product)} aria-label={`View ${product.name}`}>
      {productImage(product)?<img src={absoluteImage(productImage(product))} alt={product.name} loading="lazy"/>:<span>{String(product.name||'M').slice(0,1)}</span>}
      {product.vto_eligible&&<i>✧ Virtual Try-On</i>}
     </button>
     <div className="v2-home-product-meta"><small>{product.brand||product.category_name||'COLLECTION'}</small><h3><button type="button" onClick={()=>onProductSelect?.(product)}>{product.name}</button></h3><b>{money(product.selling_price)}</b><div>
      <button type="button" onClick={()=>onProductSelect?.(product)}>View details</button>
      {product.vto_eligible&&<button type="button" onClick={()=>{window.location.href='/try-on?product_id='+encodeURIComponent(product.id)}}>Try On ↗</button>}
     </div></div>
    </article>)}
   </div>
  </section>}

  <section className="v2-founder">
   <img src={HOME_IMAGES+'founder-story.webp'} alt="Retailers and shoppers connected through Menmozhi" loading="lazy"/>
   <div><span className="v2-kicker">A MARKETPLACE BUILT AROUND PEOPLE</span><h2>Good products.<br/><em>More ways to discover.</em></h2><p>Menmozhi Retail brings products, local retailers and shoppers together through a convenient digital shopping experience, with Virtual Try-On available for supported products.</p><button type="button" className="v2-btn v2-btn-glass" onClick={onExplore}>Discover the marketplace ↗</button></div>
  </section>

  <section className="v2-seller">
   <div><span className="v2-kicker">FOR RETAILERS & BRANDS</span><h2>Bring your collections<br/>closer to customers.</h2><p>Manage your product catalogue, branches, inventory and orders through the Menmozhi Retail platform.</p></div>
   <button type="button" className="v2-btn v2-btn-gold" onClick={onRetailerLogin}>Retailer sign in ↗</button>
  </section>

  <section className="v2-signup">
   <div><span className="v2-kicker">YOUR NEXT FAVOURITE FIND IS WAITING</span><h2>Ready to discover something new?</h2><p>Create an account to save favourites, follow orders and shop with confidence.</p><button type="button" className="v2-btn v2-btn-gold" onClick={()=>{window.location.href='/register'}}>Create your account ↗</button><button type="button" className="v2-login-link" onClick={()=>{window.location.href='/login'}}>Already a member? Log in</button></div>
   <img src={HOME_IMAGES+'founder-portrait.webp'} alt="Menmozhi Retail team" loading="lazy"/>
  </section>
 </>;
}
