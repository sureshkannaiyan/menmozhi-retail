/**
 * Resolve product images to the application's established static uploads path.
 * New uploads and older database records use /uploads/products/<filename>.
 * URLs saved by the previous media-route rollout are normalized back to this
 * same path, which is mounted by FastAPI and proxied by the production web server.
 */
export function productImageUrl(value){
 if(!value)return '';
 const raw=String(value).trim();
 if(!raw)return '';
 if(/^(data:|blob:)/i.test(raw))return raw;
 try{
  const parsed=new URL(raw,window.location.origin);
  const mediaMarkers=['/api/v1/media/products/','/uploads/products/'];
  const isSameOrigin=parsed.origin===window.location.origin;
  for(const marker of mediaMarkers){
   const index=parsed.pathname.indexOf(marker);
   if(index>=0&&isSameOrigin){
    const filename=parsed.pathname.slice(index+marker.length);
    if(filename&&!filename.includes('/')&&!filename.includes('..')){
     parsed.pathname='/uploads/products/'+filename;
     return parsed.toString();
    }
   }
  }
  return parsed.toString();
 }catch{
  return raw;
 }
}
