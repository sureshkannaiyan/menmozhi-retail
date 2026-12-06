"""Separate gateway credentials for retailer sales and Menmozhi platform billing."""
import base64, hashlib
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models import BusinessSetting

def _fernet():
    key=base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
    return Fernet(key)

def save_retailer_credentials(db:Session,key_id:str,key_secret:str,webhook_secret:str=''):
    if not key_id.startswith(('rzp_test_','rzp_live_')) or not key_secret.strip():
        raise HTTPException(400,'Provide a valid Razorpay Key ID and Key Secret')
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='retailer_razorpay'))
    if not row: row=BusinessSetting(key='retailer_razorpay',value={}); db.add(row)
    f=_fernet(); row.value={'key_id':key_id.strip(),'key_secret_enc':f.encrypt(key_secret.encode()).decode(),'webhook_secret_enc':f.encrypt(webhook_secret.encode()).decode() if webhook_secret else '', 'mode':'test' if key_id.startswith('rzp_test_') else 'live'}
    db.commit()

def retailer_credentials(db:Session):
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='retailer_razorpay'))
    if not row or not row.value.get('key_id') or not row.value.get('key_secret_enc'):
        raise HTTPException(503,'Retailer Razorpay account is not configured by the business administrator')
    try:
        f=_fernet(); v=row.value
        return {'key_id':v['key_id'],'key_secret':f.decrypt(v['key_secret_enc'].encode()).decode(),'webhook_secret':f.decrypt(v['webhook_secret_enc'].encode()).decode() if v.get('webhook_secret_enc') else '', 'mode':v.get('mode','test')}
    except (InvalidToken,KeyError): raise HTTPException(503,'Retailer Razorpay credentials cannot be decrypted; reconfigure the account')

def menmozhi_credentials():
    key_id=settings.MENMOZHI_RAZORPAY_KEY_ID or settings.RAZORPAY_KEY_ID
    secret=settings.MENMOZHI_RAZORPAY_KEY_SECRET or settings.RAZORPAY_KEY_SECRET
    webhook=settings.MENMOZHI_RAZORPAY_WEBHOOK_SECRET or settings.RAZORPAY_WEBHOOK_SECRET
    if not key_id or not secret: raise HTTPException(503,'Menmozhi Razorpay credentials are not configured')
    return {'key_id':key_id,'key_secret':secret,'webhook_secret':webhook,'mode':'test' if key_id.startswith('rzp_test_') else 'live'}
