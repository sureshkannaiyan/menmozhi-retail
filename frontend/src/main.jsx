import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import 'bootstrap/dist/css/bootstrap.min.css';
import './styles.css';
import App from './App.jsx';
function RequestActivity(){const [pending,setPending]=useState(0);useEffect(()=>{const update=e=>setPending(e.detail?.pending||0);window.addEventListener('mm-request-state',update);return()=>window.removeEventListener('mm-request-state',update)},[]);return pending>0?<div className="mm-global-loading" role="status" aria-live="polite"><span className="mm-spinner"/>Processing your request…</div>:null;}
createRoot(document.getElementById('root')).render(<React.StrictMode><><App/><RequestActivity/></></React.StrictMode>);
