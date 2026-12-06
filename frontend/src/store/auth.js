import {create} from 'zustand';
import axios from 'axios';
export const api=axios.create({baseURL:import.meta.env.VITE_API_URL||'/api/v1'});
let pendingRequests=0;
function publishRequestState(){if(typeof window!=='undefined')window.dispatchEvent(new CustomEvent('mm-request-state',{detail:{pending:pendingRequests}}));}
api.interceptors.request.use(config=>{pendingRequests+=1;publishRequestState();return config;},error=>Promise.reject(error));
function finishRequest(){pendingRequests=Math.max(0,pendingRequests-1);publishRequestState();}
api.interceptors.response.use(response=>{finishRequest();return response;},error=>{finishRequest();return Promise.reject(error);});
export const useAuth=create((set,get)=>({token:localStorage.getItem('access_token'),refreshToken:localStorage.getItem('refresh_token'),user:null,loading:false,
  setSession:(token,user,refreshToken=get().refreshToken)=>{localStorage.setItem('access_token',token);if(refreshToken){localStorage.setItem('refresh_token',refreshToken);set({refreshToken});}api.defaults.headers.common.Authorization=`Bearer ${token}`;set({token,user});},
  login:async(email,password,captcha_id,captcha_answer)=>{set({loading:true});try{const {data}=await api.post('/auth/login',{email,password,captcha_id,captcha_answer});get().setSession(data.access_token,data.user,data.refresh_token);return true;}finally{set({loading:false});}},
  restore:async()=>{const token=get().token;if(!token)return;api.defaults.headers.common.Authorization=`Bearer ${token}`;try{const {data}=await api.get('/auth/me');set({user:data});}catch{localStorage.removeItem('access_token');set({token:null,user:null});}},
  logout:async()=>{try{await api.post('/auth/logout')}catch{}localStorage.removeItem('access_token');localStorage.removeItem('refresh_token');delete api.defaults.headers.common.Authorization;set({token:null,refreshToken:null,user:null});}
}));

api.interceptors.response.use(r=>r,async error=>{const original=error.config;if(error.response?.status===401&&!original?._retry){original._retry=true;const refresh=useAuth.getState().refreshToken;if(refresh){try{const {data}=await api.post('/auth/refresh',{refresh_token:refresh});useAuth.getState().setSession(data.access_token,useAuth.getState().user,refresh);original.headers.Authorization=`Bearer ${data.access_token}`;return api(original)}catch{useAuth.getState().logout()}}}return Promise.reject(error)});
