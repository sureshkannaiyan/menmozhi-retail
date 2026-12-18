import {create} from 'zustand';
import axios from 'axios';

// Some private browsing modes and locked-down browsers throw when localStorage
// is accessed. Keep authentication functional for the current tab with an
// in-memory fallback instead of failing every Axios request.
const volatileStorage = new Map();
function safeStorageGet(key){
 try{
  const value=window.localStorage.getItem(key);
  if(value!==null){volatileStorage.set(key,value);return value;}
 }catch{}
 // Some browsers allow localStorage reads but reject writes (for example,
 // private mode or a full storage quota). Try tab-scoped storage next.
 try{
  const value=window.sessionStorage.getItem(key);
  if(value!==null){volatileStorage.set(key,value);return value;}
 }catch{}
 return volatileStorage.has(key)?volatileStorage.get(key):null;
}
function safeStorageSet(key,value){
 const text=String(value);
 volatileStorage.set(key,text);
 try{window.localStorage.setItem(key,text);return;}catch{}
 try{window.sessionStorage.setItem(key,text)}catch{}
}
function safeStorageRemove(key){
 volatileStorage.delete(key);
 try{window.localStorage.removeItem(key)}catch{}
 try{window.sessionStorage.removeItem(key)}catch{}
}
function detectLoginDevice(){
 const params=new URLSearchParams(window.location.search);
 if(window.location.pathname==='/kiosk'||params.get('mode')==='kiosk')return {type:'kiosk',mode:'kiosk'};
 const ua=navigator.userAgent||'';
 if(/smart-tv|smarttv|hbbtv|googletv|appletv|tizen|webos|netcast/i.test(ua))return {type:'smart_tv',mode:'web'};
 if(/ipad|tablet|kindle|silk/i.test(ua)||(/android/i.test(ua)&&!/mobile/i.test(ua)))return {type:'tablet',mode:'web'};
 if(/iphone|ipod|android|mobile|windows phone|blackberry/i.test(ua))return {type:'mobile',mode:'web'};
 return {type:'desktop',mode:'web'};
}
export const api=axios.create({baseURL:import.meta.env.VITE_API_URL||'/api/v1',withCredentials:true});
let pendingRequests=0;
function publishRequestState(){if(typeof window!=='undefined')window.dispatchEvent(new CustomEvent('mm-request-state',{detail:{pending:pendingRequests}}));}
api.interceptors.request.use(config=>{pendingRequests+=1;publishRequestState();const sessionId=safeStorageGet('active_session_id');if(sessionId){config.headers=config.headers||{};config.headers['X-Session-ID']=sessionId;}return config;},error=>Promise.reject(error));
function finishRequest(){pendingRequests=Math.max(0,pendingRequests-1);publishRequestState();}
api.interceptors.response.use(response=>{finishRequest();return response;},error=>{finishRequest();return Promise.reject(error);});
export const useAuth=create((set,get)=>({token:safeStorageGet('access_token'),refreshToken:safeStorageGet('refresh_token'),sessionId:safeStorageGet('active_session_id'),user:null,loading:false,
  setSession:(token,user,refreshToken=get().refreshToken,sessionId=get().sessionId)=>{safeStorageSet('access_token',token);if(refreshToken){safeStorageSet('refresh_token',refreshToken);set({refreshToken});}if(sessionId){safeStorageSet('active_session_id',sessionId);}api.defaults.headers.common.Authorization=`Bearer ${token}`;set({token,user,sessionId});},
  login:async(email,password,captcha_id,captcha_answer)=>{set({loading:true});try{const device=detectLoginDevice();const {data}=await api.post('/auth/login',{email,password,captcha_id,captcha_answer},{headers:{'X-Device-Type':device.type,'X-Device-Mode':device.mode,'X-Device-Name':(typeof navigator!=='undefined'&&navigator.platform)||'Web browser'}});get().setSession(data.access_token,data.user,data.refresh_token,data.session_id);return true;}finally{set({loading:false});}},
  restore:async()=>{const token=get().token;if(!token)return;api.defaults.headers.common.Authorization=`Bearer ${token}`;try{const {data}=await api.get('/auth/me');set({user:data});}catch{safeStorageRemove('access_token');safeStorageRemove('active_session_id');set({token:null,user:null,sessionId:null});}},
  logout:async()=>{const refreshToken=get().refreshToken;const sessionId=get().sessionId;safeStorageRemove('access_token');safeStorageRemove('refresh_token');safeStorageRemove('active_session_id');delete api.defaults.headers.common.Authorization;set({token:null,refreshToken:null,sessionId:null,user:null});if(typeof window!=='undefined'){window.dispatchEvent(new CustomEvent('mm-auth-logout'));}try{await api.post('/auth/logout',{refresh_token:refreshToken||undefined},{headers:sessionId?{'X-Session-ID':sessionId}:{}})}catch{/* Local sign-out must succeed even when the API is unavailable. */}finally{if(typeof window!=='undefined')window.location.assign('/');}}
}));

api.interceptors.response.use(r=>r,async error=>{const original=error.config;if(error.response?.status===401&&!original?._retry){original._retry=true;const refresh=useAuth.getState().refreshToken;if(refresh){try{const {data}=await api.post('/auth/refresh',{refresh_token:refresh});useAuth.getState().setSession(data.access_token,useAuth.getState().user,refresh);original.headers.Authorization=`Bearer ${data.access_token}`;return api(original)}catch{useAuth.getState().logout()}}}return Promise.reject(error)});
