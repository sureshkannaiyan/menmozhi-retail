import {api} from '../store/auth';

/**
 * Resolve uploaded product images through the API media route.
 * Older database rows keep /uploads/products/<uuid> paths; rewrite those
 * paths to the API route so they work with both Caddy and the bundled Nginx.
 */
export function productImageUrl(value){
 if(!value)return '';
 const raw=String(value).trim();
 if(!raw)return '';
 if(/^(data:|blob:)/i.test(raw))return raw;
 try{
  const parsed=new URL(raw,window.location.origin);
  const localImage=parsed.origin===window.location.origin;
  const marker='/uploads/products/';
  const index=parsed.pathname.indexOf(marker);
  if(localImage&&index>=0){
   const filename=parsed.pathname.slice(index+marker.length);
   if(filename&&!filename.includes('/')){
    const apiBase=new URL(api.defaults.baseURL||'/api/v1',window.location.origin);
    const prefix=apiBase.pathname.replace(/\/+$/,'');
    apiBase.pathname=`${prefix}/media/products/${filename}`;
    apiBase.search=parsed.search;
    apiBase.hash=parsed.hash;
    return apiBase.toString();
   }
  }
  return parsed.toString();
 }catch{
  return raw;
 }
}
