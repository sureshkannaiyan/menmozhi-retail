import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import 'bootstrap/dist/css/bootstrap.min.css';
import './styles.css';
import './menmozhi-marketplace.css';
import './account-edit-layout.css';
import './dashboard-theme.css';
import App from './App.jsx';
function RequestActivity(){
 const [pending,setPending]=useState(0);
 const [visible,setVisible]=useState(false);
 useEffect(()=>{
  const update=e=>setPending(Math.max(0,Number(e.detail?.pending)||0));
  window.addEventListener('mm-request-state',update);
  return()=>window.removeEventListener('mm-request-state',update);
 },[]);
 useEffect(()=>{
  const timer=window.setTimeout(()=>setVisible(pending>0),pending>0?180:280);
  return()=>window.clearTimeout(timer);
 },[pending]);
 return visible?<div className="mm-global-loading" role="status" aria-live="polite">Loading…</div>:null;
}
createRoot(document.getElementById('root')).render(<React.StrictMode><><App/><RequestActivity/></></React.StrictMode>);
