import React from 'react';

// Retailer-specific landing page. All content is supplied by that tenant's
// Business Profile, Branding and Homepage Settings; no retailer names/assets
// are hard-coded into the shared storefront.
export default function HomePage({business={},branding={},settings={},onExplore}){
 const title=settings.hero_title||`Welcome to ${business.display_name||'our store'}`;
 const subtitle=settings.hero_subtitle||business.tagline||'Discover our latest collections, handpicked for you.';
 const heroImage=settings.hero_image_url||settings.banner_image_url||'';
 const benefits=Array.isArray(settings.benefits)?settings.benefits:[
  'Curated collections','Trusted quality','Easy and secure shopping'
 ];
 return <>
  <section className={`shop-hero ${heroImage?'has-hero-image':''}`} style={heroImage?{backgroundImage:`linear-gradient(90deg,rgba(8,35,77,.84),rgba(8,35,77,.25)),url("${heroImage}")`}:{}}>
   <div className="shop-hero-copy">
    <span className="hero-kicker">{settings.hero_kicker||'THE COLLECTION'}</span>
    <h1>{title}</h1><p>{subtitle}</p>
    <button onClick={onExplore}>{settings.hero_cta_label||'Explore collection'} <span>→</span></button>
   </div>
   {!heroImage&&<div className="hero-art" aria-hidden="true"><div className="hero-orbit orbit-one"/><div className="hero-orbit orbit-two"/><div className="hero-tag">{settings.hero_badge||'NEW'}<br/>{settings.hero_badge_subtitle||'SEASON'}</div><div className="hero-spark">✦</div></div>}
  </section>
  {settings.show_benefits!==false&&<section className="shop-benefits">{benefits.slice(0,4).map((b,i)=><span key={`${i}-${b}`}>✦ {b}</span>)}</section>}
 </>;
}
