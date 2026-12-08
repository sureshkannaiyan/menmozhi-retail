from datetime import datetime, timedelta, timezone
import secrets, random, smtplib
from email.message import EmailMessage
from hashlib import sha256
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import select, func, or_
from redis import Redis
from rq import Queue
from app.core.config import settings
from app.core.database import get_db
from app.core.security import verify_password, create_access_token, hash_password, digest_value, validate_password_strength
from app.models import User, Role, Permission, RolePermission, UserPermission, UserBranchAccess, AuthChallenge, CaptchaChallenge, UserSession, LoginHistory, BusinessSetting, Branch, AuditLog
from app.models.catalog import Product
from app.schemas.auth import LoginIn, RefreshIn, TokenOut, UserOut, BranchIn, BusinessIn, StaffCreateIn, StaffUpdateIn, OtpRequestIn, OtpVerifyIn, PasswordResetIn, CaptchaVerifyIn
from app.api.deps import current_user, allow_roles, has_permission, allowed_branch_ids
from app.services.realtime import publish_event, redis_event_stream
from app.services.device_analytics import classify_device_type
router=APIRouter()
def user_out(u): return UserOut(id=u.id,email=u.email,full_name=u.full_name,role=(u.role.code if u.role else 'unassigned'),is_active=u.is_active)
def audit(db, actor, action, typ, rid=None, before=None, after=None, request=None):
    db.add(AuditLog(actor_user_id=actor.id if actor else None,action=action,resource_type=typ,resource_id=rid,before_data=before,after_data=after,ip_address=request.client.host if request and request.client else None))
def send_email(to_email: str, subject: str, body: str, html: str | None = None):
    if not settings.SMTP_HOST or not settings.SMTP_FROM:
        if settings.APP_ENV == "development":
            return False
        raise HTTPException(status_code=503, detail="Email delivery is not configured")
    msg = EmailMessage(); msg["Subject"] = subject; msg["From"] = settings.SMTP_FROM; msg["To"] = to_email; msg.set_content(body)
    if html: msg.add_alternative(html, subtype="html")
    try:
        smtp_class = smtplib.SMTP_SSL if settings.SMTP_USE_SSL else smtplib.SMTP
        with smtp_class(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp:
            if settings.SMTP_STARTTLS and not settings.SMTP_USE_SSL:
                smtp.starttls()
            if settings.SMTP_USER:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(msg)
    except Exception:
        raise HTTPException(status_code=503, detail="Unable to send email right now")
    return True

def check_captcha(db: Session, challenge_id: str | None, answer: str | None):
    if not challenge_id or not answer: raise HTTPException(status_code=400, detail="Complete the CAPTCHA")
    challenge = db.get(CaptchaChallenge, challenge_id)
    now = datetime.now(timezone.utc)
    if not challenge or challenge.consumed_at or challenge.expires_at <= now or challenge.answer_hash != digest_value(answer.strip().lower()):
        raise HTTPException(status_code=400, detail="CAPTCHA is incorrect or expired. Refresh and try again.")
    challenge.consumed_at = now

def issue_otp(db: Session, email: str, purpose: str, request: Request):
    now = datetime.now(timezone.utc)
    recent = db.scalar(select(AuthChallenge).where(AuthChallenge.email == email, AuthChallenge.purpose == purpose).order_by(AuthChallenge.created_at.desc()))
    if recent and recent.created_at > now - timedelta(seconds=settings.OTP_RESEND_SECONDS):
        raise HTTPException(status_code=429, detail="Please wait before requesting another code")
    code = f"{secrets.randbelow(1000000):06d}"
    db.add(AuthChallenge(email=email, purpose=purpose, code_hash=digest_value(code), expires_at=now + timedelta(minutes=settings.OTP_TTL_MINUTES), request_ip=request.client.host if request.client else None))
    html = f'''<!doctype html><html><body style="margin:0;background:#f2f6fc;font-family:Arial,sans-serif;color:#17365f;padding:32px 12px"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#fff;border-radius:18px;overflow:hidden"><tr><td style="padding:24px 30px;background:linear-gradient(110deg,#124aa7,#168bd5);color:#fff"><div style="font-size:12px;letter-spacing:2px;font-weight:bold">MENMOZHI TECHNOLOGIES</div><div style="font-size:22px;font-weight:bold;margin-top:10px">Email verification</div></td></tr><tr><td style="padding:30px"><p style="font-size:15px">Use the verification code below to continue.</p><div style="font-size:32px;letter-spacing:8px;font-weight:bold;text-align:center;color:#1557b8;background:#eef5ff;border-radius:12px;padding:18px;margin:24px 0">{code}</div><p style="font-size:13px;color:#637895">This code expires in {settings.OTP_TTL_MINUTES} minutes. Do not share it with anyone.</p><p style="font-size:12px;color:#8a9ab0">If you did not request this code, you can safely ignore this email.</p></td></tr><tr><td style="padding:18px 30px;background:#f7f9fc;color:#8a9ab0;font-size:11px">© Menmozhi Technologies Pvt Ltd</td></tr></table></td></tr></table></body></html>'''
    sent = send_email(email, "Virtual TryOn Vetification code", f"Your verification code is {code}. It expires in {settings.OTP_TTL_MINUTES} minutes.", html)
    db.commit()
    result = {"ok": True, "message": "If the account is eligible, a verification code has been sent."}
    if not sent and settings.APP_ENV == "development": result["development_code"] = code
    return result

def consume_otp(db: Session, email: str, purpose: str, code: str):
    now = datetime.now(timezone.utc)
    challenge = db.scalar(select(AuthChallenge).where(AuthChallenge.email == email, AuthChallenge.purpose == purpose, AuthChallenge.consumed_at.is_(None), AuthChallenge.expires_at > now).order_by(AuthChallenge.created_at.desc()))
    if not challenge or challenge.code_hash != digest_value(code):
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired")
    challenge.consumed_at = now

@router.get('/auth/captcha')
def captcha(db: Session = Depends(get_db)):
    a, b = random.SystemRandom().randint(2, 9), random.SystemRandom().randint(1, 9)
    challenge = CaptchaChallenge(answer_hash=digest_value(str(a+b)), expires_at=datetime.now(timezone.utc)+timedelta(minutes=settings.CAPTCHA_TTL_MINUTES))
    db.add(challenge); db.commit()
    return {"challenge_id": challenge.id, "question": f"What is {a} + {b}?", "expires_in_seconds": settings.CAPTCHA_TTL_MINUTES*60}

@router.post('/auth/login',response_model=TokenOut)
def login(data:LoginIn,request:Request,db:Session=Depends(get_db)):
    check_captcha(db, data.captcha_id, data.captcha_answer)
    user=db.scalar(select(User).where(User.email==data.email.lower()))
    ok=bool(user and user.is_active and user.is_verified and verify_password(data.password,user.password_hash))
    db.add(LoginHistory(user_id=user.id if user else None,email_attempted=data.email.lower(),success=ok,ip_address=request.client.host if request.client else None))
    if not ok:
        db.commit()
        if user and user.is_active and not user.is_verified:
            raise HTTPException(status_code=403, detail="Email verification is required. Request a verification code.")
        raise HTTPException(status_code=401,detail="Invalid email or password")
    raw=uuid4().hex+uuid4().hex
    device_type=classify_device_type(request.headers.get('user-agent'),request.headers.get('x-device-type'),request.headers.get('x-device-mode'))
    session=UserSession(user_id=user.id,refresh_token_hash=sha256(raw.encode()).hexdigest(),device=request.headers.get('x-device-name','Web browser'),device_type=device_type,ip_address=request.client.host if request.client else None,user_agent=request.headers.get('user-agent'),expires_at=datetime.now(timezone.utc)+timedelta(days=settings.REFRESH_TOKEN_DAYS))
    db.add(session); audit(db,user,'auth.login','user',user.id,request=request); db.commit()
    return TokenOut(access_token=create_access_token(user.id,user.role.code),refresh_token=raw,user=user_out(user),session_id=session.id)
@router.post('/auth/otp/request')
def request_otp(data: OtpRequestIn, request: Request, db: Session = Depends(get_db)):
    email = data.email.lower(); user = db.scalar(select(User).where(User.email == email))
    if not user: return {"ok": True, "message": "If the account is eligible, a verification code has been sent."}
    if data.purpose == "verify_email" and user.is_verified: return {"ok": True, "message": "Account is already verified."}
    return issue_otp(db, email, data.purpose, request)

@router.post('/auth/otp/verify')
def verify_otp(data: OtpVerifyIn, db: Session = Depends(get_db)):
    email = data.email.lower(); user = db.scalar(select(User).where(User.email == email))
    if not user: raise HTTPException(status_code=400, detail="Verification code is invalid or expired")
    consume_otp(db, email, data.purpose, data.code)
    if data.purpose == "verify_email": user.is_verified = True
    db.commit(); return {"ok": True, "verified": data.purpose == "verify_email"}

@router.post('/auth/password/reset')
def reset_password(data: PasswordResetIn, db: Session = Depends(get_db)):
    if not validate_password_strength(data.new_password): raise HTTPException(status_code=400, detail="Use at least 10 characters with uppercase, lowercase, number and symbol")
    email = data.email.lower(); user = db.scalar(select(User).where(User.email == email))
    if not user: raise HTTPException(status_code=400, detail="Verification code is invalid or expired")
    consume_otp(db, email, "password_reset", data.code)
    user.password_hash = hash_password(data.new_password)
    ended=datetime.now(timezone.utc)
    for session in db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))).all():
        session.revoked_at=ended
        session.ended_at=ended
    audit(db, user, "auth.password_reset", "user", user.id); db.commit(); return {"ok": True, "message": "Password updated. Please sign in again."}

@router.post('/auth/refresh')
def refresh(data:RefreshIn,db:Session=Depends(get_db)):
    token_hash=sha256(data.refresh_token.encode()).hexdigest()
    session=db.scalar(select(UserSession).where(UserSession.refresh_token_hash==token_hash,UserSession.revoked_at.is_(None),UserSession.expires_at>datetime.now(timezone.utc)))
    if not session: raise HTTPException(status_code=401,detail='Refresh token is invalid or expired')
    user=db.get(User,session.user_id)
    if not user or not user.is_active: raise HTTPException(status_code=401,detail='Account is inactive')
    session.last_seen_at=datetime.now(timezone.utc); db.commit()
    return {"access_token":create_access_token(user.id,user.role.code),"token_type":"bearer"}
@router.get('/auth/me',response_model=UserOut)
def me(user:User=Depends(current_user)): return user_out(user)
@router.get('/profile')
def get_profile(user:User=Depends(current_user)):
    return {"id":user.id,"email":user.email,"full_name":user.full_name,"phone":user.phone,
            "address_line1":user.address_line1,"address_line2":user.address_line2,
            "door_number":user.door_number,"building_name":user.building_name,"street_name":user.street_name,
            "city":user.city,"state":user.state,"pincode":user.pincode,
            "country":user.country or "India","role":user.role.code}

@router.put('/profile')
def update_profile(data:dict, user:User=Depends(current_user), db:Session=Depends(get_db)):
    allowed={"full_name","phone","address_line1","address_line2","door_number","building_name","street_name","city","state","pincode","country"}
    changes={}
    for key in allowed:
        if key in data:
            value=data[key]
            if value is not None and not isinstance(value,str): raise HTTPException(400,f"Invalid {key}")
            normalized=(value.strip() if isinstance(value,str) else value) or None
            if getattr(user,key)!=normalized:
                changes[key]=normalized
    if not changes:
        return {**get_profile(user),"updated":False,"message":"No changes made"}
    for key,value in changes.items(): setattr(user,key,value)
    if not user.full_name: raise HTTPException(400,"Full name is required")
    db.commit(); db.refresh(user)
    return {**get_profile(user),"updated":True,"message":"Account details updated"}

@router.post('/profile/password/otp')
def request_profile_password_otp(request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    return issue_otp(db,user.email,"profile_password_change",request)

@router.post('/profile/password')
def change_profile_password(data:dict, user:User=Depends(current_user), db:Session=Depends(get_db)):
    current=str(data.get('current_password') or '')
    new=str(data.get('new_password') or '')
    code=str(data.get('code') or '').strip()
    if not verify_password(current,user.password_hash): raise HTTPException(400,"Current password is incorrect")
    if not validate_password_strength(new): raise HTTPException(400,"New password must be at least 10 characters and include mixed character types")
    if len(code)!=6 or not code.isdigit(): raise HTTPException(400,"Enter the six-digit email verification code")
    consume_otp(db,user.email,"profile_password_change",code)
    user.password_hash=hash_password(new)
    sessions=db.scalars(select(UserSession).where(UserSession.user_id==user.id,UserSession.revoked_at.is_(None))).all()
    ended=datetime.now(timezone.utc)
    for session in sessions:
        session.revoked_at=ended
        session.ended_at=ended
    db.commit()
    return {"ok":True,"message":"Password updated. Please sign in again."}

@router.post('/auth/heartbeat')
def heartbeat(request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    now=datetime.now(timezone.utc)
    query=select(UserSession).where(UserSession.user_id==user.id,UserSession.revoked_at.is_(None),UserSession.expires_at>now)
    session_id=request.headers.get('x-session-id')
    if session_id:
        query=query.where(UserSession.id==session_id)
    s=db.scalar(query.order_by(UserSession.last_seen_at.desc()))
    if s:
        s.last_seen_at=now
        db.commit()
        publish_event("retail:live-operations","session_heartbeat",{
            "session_id":s.id,"user_id":user.id,"name":user.full_name,"email":user.email,
            "role":user.role.code,"device":s.device,"device_type":s.device_type,"ip":s.ip_address,
            "created_at":s.created_at.isoformat(),"last_seen_at":now.isoformat()
        })
    return {"ok":True,"last_seen_at":now}
@router.post('/auth/logout')
def logout(user:User=Depends(current_user),db:Session=Depends(get_db),request:Request=None):
    query=select(UserSession).where(UserSession.user_id==user.id,UserSession.revoked_at.is_(None))
    session_id=request.headers.get('x-session-id') if request else None
    if session_id:
        query=query.where(UserSession.id==session_id)
    sessions=db.scalars(query).all()
    revoked_at=datetime.now(timezone.utc)
    for s in sessions:
        s.revoked_at=revoked_at
        s.ended_at=revoked_at
    audit(db,user,'auth.logout','user_session',None,request=request); db.commit()
    for s in sessions:
        publish_event("retail:live-operations","session_logout",{"session_id":s.id,"user_id":user.id})
    return {"ok":True}
@router.get('/dashboard/summary')
def summary(user:User=Depends(current_user),db:Session=Depends(get_db)):
    active=db.scalar(select(func.count(UserSession.id)).where(UserSession.revoked_at.is_(None),UserSession.expires_at>datetime.now(timezone.utc),UserSession.last_seen_at>datetime.now(timezone.utc)-timedelta(minutes=5))) or 0
    branches=db.scalar(select(func.count(Branch.id)).where(Branch.is_active.is_(True))) or 0
    users=db.scalar(select(func.count(User.id)).where(User.is_active.is_(True))) or 0
    return {"active_sessions":active,"active_branches":branches,"active_users":users,"role":user.role.code}
@router.get('/business')
def get_business(user:User=Depends(current_user),db:Session=Depends(get_db)):
    s=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='profile'))
    return s.value if s else {}
@router.put('/business')
def put_business(data:BusinessIn,request:Request,user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
    if not has_permission(db,user,'business.manage'): raise HTTPException(403,'Missing permission: business.manage')
    s=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='profile'))
    before=s.value if s else None
    if not s: s=BusinessSetting(key='profile',value=data.model_dump()); db.add(s)
    else: s.value=data.model_dump()
    audit(db,user,'business.profile.update','business_setting',s.id,before,data.model_dump(),request); db.commit()
    return s.value
@router.get('/branches')
def list_branches(user:User=Depends(current_user),db:Session=Depends(get_db)):
    # Super Admin sees all branches. A retailer sees its own branches and shared
    # legacy/global branches; assigned staff remain restricted to their scope.
    scope=allowed_branch_ids(db,user)
    query=select(Branch).order_by(Branch.name)
    if user.role.code == "admin":
        tenant_id=user.retailer_id or user.id
        query=query.where(or_(Branch.retailer_id==tenant_id,Branch.retailer_id.is_(None)))
    elif user.role.code != "super_admin" and scope is not None:
        query=query.where(Branch.id.in_(scope))
    return [{"id":b.id,"code":b.code,"name":b.name,"city":b.city,"state":b.state,"is_active":b.is_active} for b in db.scalars(query).all()]

@router.post('/branches')
def create_branch(data:BranchIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code not in ('admin','super_admin') and not has_permission(db,user,'branch.manage'):
        raise HTTPException(403,'Missing permission: branch.manage')
    code=data.code.strip().upper()
    name=data.name.strip()
    if not code or not name:
        raise HTTPException(400,'Branch code and name are required')
    if db.scalar(select(Branch).where(Branch.code==code)):
        raise HTTPException(409,'Branch code already exists')
    values=data.model_dump()
    values.update(code=code,name=name,email=str(data.email).strip() if data.email else None)
    if user.role.code == "admin": values["retailer_id"]=user.retailer_id or user.id
    b=Branch(**values); db.add(b); db.flush()
    audit(db,user,'branch.create','branch',b.id,after=values,request=request); db.commit()
    return {"id":b.id,"code":b.code,"name":b.name,"city":b.city,"state":b.state,"is_active":b.is_active}

@router.get('/my/permissions')
def my_permissions(user:User=Depends(current_user),db:Session=Depends(get_db)):
    codes=[permission.code for permission in db.scalars(select(Permission).order_by(Permission.code)).all()
           if has_permission(db,user,permission.code)]
    return {"role":user.role.code,"permissions":codes}
@router.get('/operations/live/events')
def live_ops_events(user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
    db.close()
    return StreamingResponse(redis_event_stream("retail:live-operations",{"connected":True}),
        media_type="text/event-stream",
        headers={"Cache-Control":"no-cache, no-transform","X-Accel-Buffering":"no","Connection":"keep-alive"})

@router.get('/operations/live')
def live_ops(user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
    cutoff=datetime.now(timezone.utc)-timedelta(minutes=5)
    rows=db.execute(select(UserSession,User).join(User).where(UserSession.revoked_at.is_(None),UserSession.expires_at>datetime.now(timezone.utc),UserSession.last_seen_at>cutoff).order_by(UserSession.last_seen_at.desc())).all()
    return [{"session_id":s.id,"user_id":u.id,"name":u.full_name,"email":u.email,"role":u.role.code,"device":s.device,"ip":s.ip_address,"last_seen_at":s.last_seen_at} for s,u in rows]
@router.get('/permissions')
def list_permissions(user: User = Depends(allow_roles('admin','super_admin')), db: Session = Depends(get_db)):
    return [{"code":p.code,"description":p.description} for p in db.scalars(select(Permission).order_by(Permission.code)).all()]

@router.get('/roles')
def list_roles(user: User = Depends(allow_roles('admin','super_admin')), db: Session = Depends(get_db)):
    allowed = ('admin','end_user','customer') if user.role.code in ('super_admin','admin') else ('end_user','customer')
    rows=db.scalars(select(Role).order_by(Role.name)).all()
    return [{"code":r.code,"name":r.name} for r in rows if r.code in allowed]

@router.get('/users')
def list_users(user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
    rows=[]
    user_query=select(User).options(selectinload(User.role)).order_by(User.created_at.desc())
    if user.role.code == 'admin':
        tenant_id=user.retailer_id or user.id
        user_query=user_query.where(User.id!=user.id,or_(User.retailer_id==tenant_id,User.parent_user_id==user.id))
    for u in db.scalars(user_query).all():
        branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==u.id)).all())
        overrides=db.execute(select(Permission.code,UserPermission.granted).join(UserPermission,UserPermission.permission_id==Permission.id).where(UserPermission.user_id==u.id)).all()
        rows.append({**user_out(u).model_dump(),"phone":u.phone,"is_verified":u.is_verified,"branch_ids":branch_ids,"retailer_id":u.retailer_id,"parent_user_id":u.parent_user_id,"permission_overrides":[{"code":c,"granted":g} for c,g in overrides]})
    return rows

@router.post('/users')
def create_staff(data: StaffCreateIn, request: Request, user: User = Depends(allow_roles('admin','super_admin')), db: Session = Depends(get_db)):
    if not has_permission(db,user,'user.create'): raise HTTPException(403,'Missing permission: user.create')
    email=data.email.lower()
    if db.scalar(select(User).where(User.email==email)): raise HTTPException(409,'An account with this email already exists')
    if not validate_password_strength(data.password): raise HTTPException(400,'Use at least 10 characters with uppercase, lowercase, number and symbol')
    allowed_roles = ('admin','end_user','customer') if user.role.code == 'super_admin' else ('admin','end_user','customer')
    if data.role_code not in allowed_roles: raise HTTPException(400,'You cannot create an account with this role')
    role=db.scalar(select(Role).where(Role.code==data.role_code))
    if not role: raise HTTPException(400,'Invalid role')
    tenant_user=None
    tenant_id=None
    if user.role.code == "admin":
        tenant_user=user
        tenant_id=user.retailer_id or user.id
    elif user.role.code == "super_admin" and data.role_code == "end_user":
        if not data.retailer_id:
            raise HTTPException(400,'Select the retailer account for this staff member')
        tenant_user=db.get(User,data.retailer_id)
        if not tenant_user or tenant_user.role.code!='admin' or not tenant_user.is_active:
            raise HTTPException(400,'Selected retailer account is invalid or inactive')
        tenant_id=tenant_user.retailer_id or tenant_user.id
    branches=db.scalars(select(Branch).where(Branch.id.in_(data.branch_ids))).all() if data.branch_ids else []
    if tenant_id:
        branches=[b for b in branches if b.retailer_id in (tenant_id,None)]
        if len(branches)!=len(set(data.branch_ids)):
            raise HTTPException(400,'One or more branches are outside the selected retailer account')
    if len(branches)!=len(set(data.branch_ids)):
        raise HTTPException(400,'One or more branches are invalid')
    parent_user_id=tenant_user.id if tenant_user else (user.id if user.role.code!='super_admin' else None)
    new=User(email=email,full_name=data.full_name,password_hash=hash_password(data.password),role_id=role.id,phone=data.phone,is_active=True,is_verified=False,parent_user_id=parent_user_id)
    db.add(new); db.flush()
    if data.role_code == "admin":
        new.retailer_id=new.id
    elif tenant_id:
        new.retailer_id=tenant_id
    for b in branches:
        db.add(UserBranchAccess(user_id=new.id,branch_id=b.id))
    valid_permissions=set(db.scalars(select(Permission.code).where(Permission.code.in_(data.permission_codes))).all()) if data.permission_codes else set()
    if valid_permissions != set(data.permission_codes): raise HTTPException(400,'One or more permissions are invalid')
    if data.permission_codes:
        for code in set(data.permission_codes):
            perm=db.scalar(select(Permission).where(Permission.code==code)); db.add(UserPermission(user_id=new.id,permission_id=perm.id,granted=True))
    audit(db,user,'user.create','user',new.id,after={"email":email,"role":data.role_code,"branch_ids":data.branch_ids},request=request); db.commit()
    return {**user_out(new).model_dump(),"branch_ids":data.branch_ids,"is_verified":False}

@router.patch('/users/{user_id}')
def update_staff(user_id: str, data: StaffUpdateIn, request: Request, user: User = Depends(allow_roles('admin','super_admin')), db: Session = Depends(get_db)):
    if not has_permission(db,user,'user.edit'): raise HTTPException(403,'Missing permission: user.edit')
    target=db.get(User,user_id)
    if not target or target.role.code == 'super_admin': raise HTTPException(404,'Staff account not found')
    if user.role.code == "admin" and not (target.parent_user_id==user.id or target.retailer_id==(user.retailer_id or user.id)):
        raise HTTPException(404,'Account not found')
    if user.role.code == "admin" and target.role.code == "admin" and target.parent_user_id != user.id:
        raise HTTPException(404,'Retailer account not found')
    before={"full_name":target.full_name,"phone":target.phone,"is_active":target.is_active,"retailer_id":target.retailer_id,"parent_user_id":target.parent_user_id}
    payload=data.model_dump(exclude_unset=True)
    if 'full_name' in payload: target.full_name=payload['full_name']
    if 'phone' in payload: target.phone=payload['phone']
    if 'is_active' in payload:
        if not has_permission(db,user,'user.disable'): raise HTTPException(403,'Missing permission: user.disable')
        target.is_active=payload['is_active']
        if not target.is_active:
            ended=datetime.now(timezone.utc)
            for sess in db.scalars(select(UserSession).where(UserSession.user_id==target.id,UserSession.revoked_at.is_(None))).all():
                sess.revoked_at=ended
                sess.ended_at=ended
    if 'retailer_id' in payload:
        if user.role.code != 'super_admin':
            raise HTTPException(403,'Only Super Admin can assign a staff member to a retailer')
        if target.role.code != 'end_user':
            raise HTTPException(400,'Retailer assignment is only available for Staff accounts')
        tenant=db.get(User,payload['retailer_id']) if payload['retailer_id'] else None
        if not tenant or tenant.role.code!='admin' or not tenant.is_active:
            raise HTTPException(400,'Select a valid active retailer account')
        tenant_id=tenant.retailer_id or tenant.id
        current_branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==target.id)).all())
        current_branches=db.scalars(select(Branch).where(Branch.id.in_(current_branch_ids))).all() if current_branch_ids else []
        if any(branch.retailer_id not in (tenant_id,None) for branch in current_branches):
            raise HTTPException(400,'The staff member has branch access outside this retailer. Review branch access before reassignment.')
        target.retailer_id=tenant_id
        target.parent_user_id=tenant.id
        # Re-home only unowned products created by this staff account; shared
        # catalogue items owned by other users are left untouched.
        db.query(Product).filter(
            Product.created_by==target.id,
            Product.retailer_id.is_(None),
            Product.is_published.is_(False),
            Product.is_archived.is_(False)
        ).update({Product.retailer_id:tenant_id,Product.updated_by:user.id},synchronize_session=False)
    if 'branch_ids' in payload:
        ids=payload['branch_ids'] or []; found=db.scalars(select(Branch).where(Branch.id.in_(ids))).all() if ids else []
        if user.role.code == 'admin':
            tenant_id=user.retailer_id or user.id
            found=[b for b in found if b.retailer_id in (tenant_id,None)]
            if len(found)!=len(set(ids)): raise HTTPException(400,'One or more branches are outside your retailer account')
        if len(found)!=len(set(ids)): raise HTTPException(400,'One or more branches are invalid')
        for old in db.scalars(select(UserBranchAccess).where(UserBranchAccess.user_id==target.id)).all(): db.delete(old)
        for bid in ids: db.add(UserBranchAccess(user_id=target.id,branch_id=bid))
    if 'permission_codes' in payload:
        codes=set(payload['permission_codes'] or []); perms=db.scalars(select(Permission).where(Permission.code.in_(codes))).all() if codes else []
        if len(perms)!=len(codes): raise HTTPException(400,'One or more permissions are invalid')
        for old in db.scalars(select(UserPermission).where(UserPermission.user_id==target.id)).all(): db.delete(old)
        for perm in perms: db.add(UserPermission(user_id=target.id,permission_id=perm.id,granted=True))
    audit(db,user,'user.update','user',target.id,before,payload,request); db.commit()
    return {**user_out(target).model_dump(),"phone":target.phone,"retailer_id":target.retailer_id,"parent_user_id":target.parent_user_id,"branch_ids":list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==target.id)).all())}

@router.get('/system/health')
def system_health(user:User=Depends(current_user)):
    result={"api":"healthy","database":"unknown","valkey":"unknown"}
    try:
        from app.core.database import engine
        with engine.connect() as c: c.exec_driver_sql('SELECT 1')
        result['database']='healthy'
    except Exception: result['database']='unhealthy'
    try: Redis.from_url(settings.VALKEY_URL).ping(); result['valkey']='healthy'
    except Exception: result['valkey']='unhealthy'
    result['status']='healthy' if all(result[k]=='healthy' for k in ('api','database','valkey')) else 'degraded'
    return result
