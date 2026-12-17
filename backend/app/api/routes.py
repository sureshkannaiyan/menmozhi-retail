from datetime import datetime, timedelta, timezone
import secrets, random, smtplib, logging, math, unicodedata
from email.message import EmailMessage
from hashlib import sha256
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import select, func, or_, and_, exists
from sqlalchemy.exc import IntegrityError
from redis import Redis
from rq import Queue
from app.core.config import settings
from app.core.database import get_db
from app.core.security import verify_password, create_access_token, hash_password, digest_value, validate_password_strength
from app.models import CustomerBodyMeasurements, User, Role, Permission, RolePermission, UserPermission, UserBranchAccess, AuthChallenge, CaptchaChallenge, UserSession, LoginHistory, BusinessSetting, Branch, AuditLog, Product, ShoppingCartItem, RetailOrder, CustomerAddress, Tenant
from app.schemas.auth import LoginIn, RefreshIn, TokenOut, UserOut, BranchIn, BusinessIn, StaffCreateIn, StaffUpdateIn, OtpRequestIn, OtpVerifyIn, PasswordResetIn, CaptchaVerifyIn
from app.api.deps import current_user, allow_roles, has_permission, allowed_branch_ids
from app.services.realtime import publish_event, redis_event_stream
from app.services.device_analytics import classify_device_type
from app.services.tenancy import tenant_for_user, unique_tenant_slug, tenant_setting, save_tenant_setting
router=APIRouter()
logger=logging.getLogger(__name__)

OTP_PURPOSE_LABELS = {
    "verify_email": "ACCOUNT_CREATION / EMAIL_VERIFICATION",
    "password_reset": "PASSWORD_RESET",
    "profile_password_change": "ACCOUNT_MODIFICATION / PASSWORD_CHANGE",
}


def log_otp_to_terminal(email: str, purpose: str, code: str, expires_at: datetime) -> None:
    """Write a plaintext OTP to service logs only when an operator opts in.

    OTP values are credentials. Keep this disabled unless troubleshooting,
    and restrict access and retention for the service journal.
    """
    if not settings.OTP_TERMINAL_LOG_ENABLED:
        return

    purpose_label = OTP_PURPOSE_LABELS.get(
        purpose, purpose.replace("_", " ").upper()
    )
    generated_at = datetime.now(timezone.utc)
    separator = "=" * 64
    logger.warning(
        "\n%s\nOTP GENERATED\nPurpose: %s\nEmail: %s\nOTP: %s"
        "\nGenerated at: %s\nExpires at: %s\n%s",
        separator,
        purpose_label,
        email,
        code,
        generated_at.isoformat(timespec="seconds"),
        expires_at.isoformat(timespec="seconds"),
        separator,
    )


def user_out(u):
    role = getattr(u, "role", None)
    return UserOut(id=u.id,email=u.email,full_name=u.full_name,role=role.code if role else "unassigned",is_active=u.is_active)
def audit(db, actor, action, typ, rid=None, before=None, after=None, request=None):
    db.add(AuditLog(actor_user_id=actor.id if actor else None,action=action,resource_type=typ,resource_id=rid,before_data=before,after_data=after,ip_address=request.client.host if request and request.client else None))
def send_email(to_email: str, subject: str, body: str, html: str | None = None):
    if not settings.SMTP_HOST or not settings.SMTP_FROM:
        logger.error(
            "SMTP delivery is not configured (SMTP_HOST configured=%s, SMTP_FROM configured=%s)",
            bool(settings.SMTP_HOST), bool(settings.SMTP_FROM),
        )
        if settings.APP_ENV == "development":
            return False
        raise HTTPException(status_code=503, detail="Email delivery is not configured. Please try Resend OTP later.")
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
        # Log the transport failure without logging OTP content, recipient, or credentials.
        logger.exception(
            "SMTP delivery failed (host=%s, port=%s, ssl=%s, starttls=%s)",
            settings.SMTP_HOST, settings.SMTP_PORT,
            settings.SMTP_USE_SSL, settings.SMTP_STARTTLS,
        )
        raise HTTPException(status_code=503, detail="Unable to send the verification email right now. Please try Resend OTP later.")
    return True

def check_captcha(db: Session, challenge_id: str | None, answer: str | None):
    if not challenge_id or not answer: raise HTTPException(status_code=400, detail="Complete the CAPTCHA")
    challenge = db.get(CaptchaChallenge, challenge_id)
    now = datetime.now(timezone.utc)
    normalized_answer=''.join(str(unicodedata.digit(char)) if char.isdigit() else char.lower() for char in answer.strip())
    if not challenge or challenge.consumed_at or challenge.expires_at <= now or challenge.answer_hash != digest_value(normalized_answer):
        raise HTTPException(status_code=400, detail="CAPTCHA is incorrect or expired. Refresh and try again.")
    challenge.consumed_at = now

def issue_otp(db: Session, email: str, purpose: str, request: Request):
    now = datetime.now(timezone.utc)
    recent = db.scalar(select(AuthChallenge).where(AuthChallenge.email == email, AuthChallenge.purpose == purpose).order_by(AuthChallenge.created_at.desc()))
    if recent:
        last_created = recent.created_at
        if last_created.tzinfo is None:
            last_created = last_created.replace(tzinfo=timezone.utc)
        elapsed = (now - last_created).total_seconds()
        remaining = max(0, math.ceil(settings.OTP_RESEND_SECONDS - elapsed))
        if remaining > 0:
            raise HTTPException(
                status_code=429,
                detail=f"Please wait {remaining} seconds before requesting another code",
                headers={"Retry-After": str(remaining)},
            )
    code = f"{secrets.randbelow(1000000):06d}"
    expires_at = now + timedelta(minutes=settings.OTP_TTL_MINUTES)
    db.add(AuthChallenge(email=email, purpose=purpose, code_hash=digest_value(code), expires_at=expires_at, request_ip=request.client.host if request.client else None))
    html = f'''<!doctype html><html><body style="margin:0;background:#f2f6fc;font-family:Arial,sans-serif;color:#17365f;padding:32px 12px"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#fff;border-radius:18px;overflow:hidden"><tr><td style="padding:24px 30px;background:linear-gradient(110deg,#124aa7,#168bd5);color:#fff"><div style="font-size:12px;letter-spacing:2px;font-weight:bold">MENMOZHI TECHNOLOGIES</div><div style="font-size:22px;font-weight:bold;margin-top:10px">Email verification</div></td></tr><tr><td style="padding:30px"><p style="font-size:15px">Use the verification code below to continue.</p><div style="font-size:32px;letter-spacing:8px;font-weight:bold;text-align:center;color:#1557b8;background:#eef5ff;border-radius:12px;padding:18px;margin:24px 0">{code}</div><p style="font-size:13px;color:#637895">This code expires in {settings.OTP_TTL_MINUTES} minutes. Do not share it with anyone.</p><p style="font-size:12px;color:#8a9ab0">If you did not request this code, you can safely ignore this email.</p></td></tr><tr><td style="padding:18px 30px;background:#f7f9fc;color:#8a9ab0;font-size:11px">© Menmozhi Technologies Pvt Ltd</td></tr></table></td></tr></table></body></html>'''
    sent = send_email(
        email,
        "Menmozhi customer account verification code",
        f"Your Menmozhi verification code is {code}. It expires in {settings.OTP_TTL_MINUTES} minutes.",
        html,
    )
    db.commit()
    log_otp_to_terminal(email, purpose, code, expires_at)
    result = {
        "ok": True,
        "delivery_status": "sent" if sent else "development",
        "message": "Verification code sent. Please check your inbox and spam folder.",
        "resend_after_seconds": settings.OTP_RESEND_SECONDS,
        "expires_in_seconds": settings.OTP_TTL_MINUTES * 60,
    }
    if not sent and settings.APP_ENV == "development":
        result["development_code"] = code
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
    if user and user.role.code in ("admin", "end_user", "staff", "manager"):
        retailer_tenant = db.scalar(select(Tenant).where(
            (Tenant.id == user.tenant_id) | (Tenant.owner_user_id == user.id) |
            (Tenant.owner_user_id == user.retailer_id)
        ))
        if retailer_tenant and (not retailer_tenant.account_enabled or retailer_tenant.status != "active" or retailer_tenant.deleted_at):
            db.add(LoginHistory(user_id=user.id,email_attempted=data.email.lower(),success=False,ip_address=request.client.host if request.client else None))
            db.commit()
            raise HTTPException(status_code=403, detail="This retailer account is currently disabled. Contact Menmozhi Super Admin.")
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
    if not user:
        return {"ok": True, "message": "If the account is eligible, a verification code has been sent."}
    if data.purpose == "verify_email" and user.is_verified:
        return {"ok": True, "already_verified": True, "resend_after_seconds": 0,
                "message": "This account is already verified. Please sign in."}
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


BODY_MEASUREMENT_FIELDS = {
    "height", "chest_circumference", "waist_circumference", "hip_circumference",
    "arm_length", "upper_arm_circumference", "wrist_circumference", "leg_length",
    "thigh_circumference", "calf_circumference", "ankle_circumference",
}

@router.get('/profile/body-measurements')
def get_body_measurements(user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(CustomerBodyMeasurements).where(CustomerBodyMeasurements.user_id == user.id))
    return {"unit": row.unit if row else "cm", "measurements": row.values if row else {}, "updated_at": row.updated_at if row else None}

@router.put('/profile/body-measurements')
def save_body_measurements(data: dict, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if set(data) - {"unit", "measurements"}:
        raise HTTPException(400, "Unsupported body measurement field.")
    unit = str(data.get("unit") or "cm").lower()
    if unit not in ("cm", "in"):
        raise HTTPException(400, "Choose centimetres or inches.")
    values = data.get("measurements")
    if not isinstance(values, dict) or set(values) - BODY_MEASUREMENT_FIELDS:
        raise HTTPException(400, "Invalid body measurement fields.")
    clean = {}
    for key, raw in values.items():
        if raw in (None, ""):
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise HTTPException(400, f"Enter a valid number for {key.replace('_', ' ')}.")
        if not 1 <= value <= 300:
            raise HTTPException(400, f"{key.replace('_', ' ').title()} must be between 1 and 300 {unit}.")
        clean[key] = round(value, 2)
    row = db.scalar(select(CustomerBodyMeasurements).where(CustomerBodyMeasurements.user_id == user.id))
    if row is None:
        row = CustomerBodyMeasurements(user_id=user.id, unit=unit, values=clean)
        db.add(row)
    else:
        row.unit = unit
        row.values = clean
    db.commit()
    db.refresh(row)
    return {"unit": row.unit, "measurements": row.values, "updated_at": row.updated_at}

@router.delete('/profile/body-measurements')
def delete_body_measurements(user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(CustomerBodyMeasurements).where(CustomerBodyMeasurements.user_id == user.id))
    if row:
        db.delete(row)
        db.commit()
    return {"ok": True, "message": "Body measurements removed from your profile."}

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
    now=datetime.now(timezone.utc)
    sessions=select(func.count(UserSession.id)).join(User,User.id==UserSession.user_id).where(
        UserSession.revoked_at.is_(None),UserSession.expires_at>now,UserSession.last_seen_at>now-timedelta(minutes=5)
    )
    branch_query=select(func.count(Branch.id)).where(Branch.is_active.is_(True))
    user_query=select(func.count(User.id)).where(User.is_active.is_(True))
    if user.role.code!='super_admin':
        tenant=tenant_for_user(db,user)
        sessions=sessions.where(User.tenant_id==tenant.id)
        branch_query=branch_query.where(Branch.tenant_id==tenant.id)
        user_query=user_query.where(User.tenant_id==tenant.id)
    active=db.scalar(sessions) or 0
    branches=db.scalar(branch_query) or 0
    users=db.scalar(user_query) or 0
    return {"active_sessions":active,"active_branches":branches,"active_users":users,"role":user.role.code}


@router.get('/business')
def get_business(user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code=='super_admin':
        row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='profile'))
        return row.value if row else {}
    tenant=tenant_for_user(db,user)
    return tenant_setting(db,tenant.id,'business_profile',{})


@router.put('/business')
def put_business(data:BusinessIn,request:Request,user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db),tenant_slug:str|None=None):
    if not has_permission(db,user,'business.manage'): raise HTTPException(403,'Missing permission: business.manage')
    if user.role.code=='super_admin':
        if not tenant_slug: raise HTTPException(400,'Select a retailer tenant before editing its business profile.')
        tenant=db.scalar(select(Tenant).where(Tenant.slug==tenant_slug.strip().lower()))
        if not tenant: raise HTTPException(404,'Retailer tenant not found.')
    else:
        tenant=tenant_for_user(db,user)
    before=tenant_setting(db,tenant.id,'business_profile',{})
    save_tenant_setting(db,tenant.id,'business_profile',data.model_dump())
    db.flush()
    audit(db,user,'business.profile.update','tenant_setting',tenant.id,before,data.model_dump(),request)
    db.commit()
    return data.model_dump()
@router.get('/branches')
def list_branches(user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code == "super_admin":
        query=select(Branch).order_by(Branch.name)
    else:
        tenant=tenant_for_user(db,user)
        query=select(Branch).where(Branch.tenant_id==tenant.id).order_by(Branch.name)
        scope=allowed_branch_ids(db,user)
        # No explicit branch assignment means tenant-wide staff access. Once
        # branches are assigned, restrict staff to those assigned branches.
        if scope is not None and scope:
            query=query.where(Branch.id.in_(scope))
    return [{"id":b.id,"code":b.code,"name":b.name,"city":b.city,"state":b.state,"is_active":b.is_active} for b in db.scalars(query).all()]


@router.post('/branches')
def create_branch(data:BranchIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db),tenant_slug:str|None=None):
    if user.role.code not in ('admin','super_admin') and not has_permission(db,user,'branch.manage'):
        raise HTTPException(403,'Missing permission: branch.manage')
    code=data.code.strip().upper()
    name=data.name.strip()
    if not code or not name:
        raise HTTPException(400,'Branch code and name are required')
    if user.role.code=="super_admin":
        if not tenant_slug:
            raise HTTPException(400,"Select a retailer tenant before creating a branch.")
        tenant=db.scalar(select(Tenant).where(Tenant.slug==tenant_slug.strip().lower(),Tenant.status=="active"))
        if not tenant:
            raise HTTPException(404,"Active retailer tenant not found.")
    else:
        tenant=tenant_for_user(db,user)
    code_query=select(Branch.id).where(Branch.code==code,Branch.tenant_id==tenant.id)
    if db.scalar(code_query):
        raise HTTPException(409,'Branch code already exists in this store')
    values=data.model_dump()
    values.update(code=code,name=name,email=str(data.email).strip() if data.email else None)
    values["tenant_id"]=tenant.id
    values["retailer_id"]=tenant.owner_user_id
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
def require_account_view(db:Session,user:User):
    if user.role.code in ('admin','end_user','super_admin') or has_permission(db,user,'user.view'):
        return
    raise HTTPException(403,'Missing permission: user.view')


@router.get('/permissions')
def list_permissions(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_account_view(db,user)
    return [{"code":p.code,"description":p.description} for p in db.scalars(select(Permission).order_by(Permission.code)).all()]


@router.get('/roles')
def list_roles(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_account_view(db,user)
    if user.role.code=='super_admin':
        allowed=('super_admin','admin','end_user','customer')
    elif user.role.code=='admin':
        allowed=('admin','end_user','customer')
    else:
        allowed=('admin','end_user','customer')
    rows=db.scalars(select(Role).order_by(Role.name)).all()
    result=[]
    for role in rows:
        if role.code not in allowed:
            continue
        role_permissions=db.scalars(
            select(Permission.code)
            .join(RolePermission,RolePermission.permission_id==Permission.id)
            .where(RolePermission.role_id==role.id)
            .order_by(Permission.code)
        ).all()
        result.append({"code":role.code,"name":role.name,"permission_codes":role_permissions})
    return result


def account_in_retailer_scope(db:Session,retailer:User,target:User):
    if retailer.role.code=='super_admin':
        return True
    if target.id==retailer.id:
        return True
    if target.role.code=='super_admin':
        return False
    # Backwards-compatible lightweight fixtures do not carry the tenant column;
    # actual ORM User objects always do and are checked against their tenant.
    if not hasattr(retailer,"tenant_id") or not hasattr(target,"tenant_id"):
        return retailer.role.code in ('admin','end_user') and target.role.code!='super_admin'
    tenant=tenant_for_user(db,retailer,required=False)
    if not tenant:
        return False
    if getattr(target,"tenant_id",None)==tenant.id:
        return True
    if target.role.code == "customer":
        # Customers registered through this tenant remain visible even before
        # their first purchase. Cross-tenant customers become visible after
        # placing an order with this store.
        if (
            getattr(target,"retailer_id",None)==tenant.owner_user_id
            or getattr(target,"parent_user_id",None)==tenant.owner_user_id
        ):
            return True
        order_filters=[
            RetailOrder.user_id==target.id,
            or_(
                RetailOrder.tenant_id==tenant.id,
                and_(RetailOrder.tenant_id.is_(None),RetailOrder.retailer_id==tenant.owner_user_id),
            ),
        ]
        branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==retailer.id)).all())
        if retailer.role.code not in ('admin','super_admin') and branch_ids:
            order_filters.append(or_(RetailOrder.branch_id.is_(None),RetailOrder.branch_id.in_(branch_ids)))
        return bool(db.scalar(select(exists(select(RetailOrder.id).where(*order_filters)))))
    return getattr(target,"tenant_id",None) is None and (
        getattr(target,"retailer_id",None)==tenant.owner_user_id
        or getattr(target,"parent_user_id",None)==tenant.owner_user_id
    )


def build_account_list_query(db:Session,user:User):
    user_query=select(User).options(selectinload(User.role)).order_by(User.created_at.desc())
    if user.role.code=='super_admin':
        return user_query
    if user.role.code in ('admin','end_user','staff','manager'):
        if not hasattr(user,"tenant_id"):
            return user_query.where(User.role.has(Role.code!='super_admin'))
        tenant=tenant_for_user(db,user)
        customer_order_filters=[
            RetailOrder.user_id==User.id,
            or_(
                RetailOrder.tenant_id==tenant.id,
                and_(RetailOrder.tenant_id.is_(None),RetailOrder.retailer_id==tenant.owner_user_id),
            ),
        ]
        viewer_branches=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==user.id)).all())
        if user.role.code not in ('admin','super_admin') and viewer_branches:
            customer_order_filters.append(or_(RetailOrder.branch_id.is_(None),RetailOrder.branch_id.in_(viewer_branches)))
        customer_has_tenant_order=exists(select(RetailOrder.id).where(*customer_order_filters))
        return user_query.where(or_(
            User.tenant_id==tenant.id,
            and_(
                User.tenant_id.is_(None),
                or_(User.retailer_id==tenant.owner_user_id,User.parent_user_id==tenant.owner_user_id),
            ),
            and_(User.role.has(Role.code=='customer'),customer_has_tenant_order),
        ))
    return user_query.where(User.id==user.id)


@router.get('/users')
def list_users(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_account_view(db,user)
    user_query=build_account_list_query(db,user)
    rows=[]
    for account in db.scalars(user_query).all():
        branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==account.id)).all())
        overrides=db.execute(select(Permission.code,UserPermission.granted)
            .join(UserPermission,UserPermission.permission_id==Permission.id)
            .where(UserPermission.user_id==account.id)).all()
        rows.append({
            **user_out(account).model_dump(),
            "phone":account.phone,
            "is_verified":account.is_verified,
            "branch_ids":branch_ids,
            "permission_overrides":[{"code":code,"granted":granted} for code,granted in overrides],
            "created_at":account.created_at.isoformat() if account.created_at else None,
            "deleted_at":account.deleted_at.isoformat() if account.deleted_at else None,
            "is_deleted":account.deleted_at is not None,
            "retailer_id":account.retailer_id,
            "parent_user_id":account.parent_user_id,
        })
    return rows


@router.get('/audit-logs')
def list_audit_logs(page:int=1,page_size:int=50,action:str|None=None,resource_type:str|None=None,
                    search:str|None=None,start_date:str|None=None,end_date:str|None=None,
                    user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    page=max(1,page)
    page_size=min(100,max(1,page_size))
    query=select(AuditLog,User).outerjoin(User,User.id==AuditLog.actor_user_id)
    filters=[]
    if action:
        filters.append(AuditLog.action==action)
    if resource_type:
        filters.append(AuditLog.resource_type==resource_type)
    if start_date:
        try: filters.append(AuditLog.created_at>=datetime.strptime(start_date,'%Y-%m-%d').replace(tzinfo=timezone.utc))
        except ValueError: raise HTTPException(400,'Start date must use YYYY-MM-DD')
    if end_date:
        try: filters.append(AuditLog.created_at<datetime.strptime(end_date,'%Y-%m-%d').replace(tzinfo=timezone.utc)+timedelta(days=1))
        except ValueError: raise HTTPException(400,'End date must use YYYY-MM-DD')
    if search and search.strip():
        needle='%'+search.strip()+'%'
        filters.append(or_(AuditLog.action.ilike(needle),AuditLog.resource_type.ilike(needle),
            AuditLog.resource_id.ilike(needle),User.full_name.ilike(needle),User.email.ilike(needle)))
    query=query.where(*filters)
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    records=db.execute(query.order_by(AuditLog.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
    return {
        'items':[{
            'id':log.id,'action':log.action,'resource_type':log.resource_type,'resource_id':log.resource_id,
            'actor_name':actor.full_name if actor else 'System','actor_email':actor.email if actor else None,
            'before_data':log.before_data,'after_data':log.after_data,'reason':log.reason,
            'ip_address':log.ip_address,'created_at':log.created_at
        } for log,actor in records],
        'total':total,'page':page,'page_size':page_size,'pages':(total+page_size-1)//page_size
    }


@router.post('/users')
def create_staff(data: StaffCreateIn, request: Request, user: User = Depends(allow_roles('admin','super_admin')), db: Session = Depends(get_db)):
    if not has_permission(db,user,'user.create'): raise HTTPException(403,'Missing permission: user.create')
    email=data.email.lower()
    if db.scalar(select(User).where(User.email==email)): raise HTTPException(409,'An account with this email already exists')
    if not validate_password_strength(data.password): raise HTTPException(400,'Use at least 10 characters with uppercase, lowercase, number and symbol')
    # Customer accounts are self-registered through the public OTP-verified
    # registration flow. Workspace account management is for retailer staff;
    # only Super Admin may create retailer administrators.
    allowed_roles=('admin','end_user') if user.role.code=='super_admin' else ('end_user',)
    if data.role_code not in allowed_roles:
        raise HTTPException(400,'Retailer accounts can create staff and customer accounts only. Only Super Admin can create another retailer.')
    role=db.scalar(select(Role).where(Role.code==data.role_code))
    if not role: raise HTTPException(400,'Invalid role')
    branches=db.scalars(select(Branch).where(Branch.id.in_(data.branch_ids))).all() if data.branch_ids else []
    parent_tenant=tenant_for_user(db,user,required=False) if user.role.code!='super_admin' else None
    if parent_tenant:
        branches=[
            b for b in branches
            if b.tenant_id==parent_tenant.id or (b.tenant_id is None and b.retailer_id==parent_tenant.owner_user_id)
        ]
        if len(branches)!=len(set(data.branch_ids)):
            raise HTTPException(400,'One or more branches are outside your retailer tenant')
        for branch in branches:
            if branch.tenant_id is None:
                branch.tenant_id=parent_tenant.id
    if len(branches)!=len(set(data.branch_ids)):
        raise HTTPException(400,'One or more branches are invalid')
    branch_tenants={b.tenant_id for b in branches if b.tenant_id}
    if user.role.code=='super_admin' and data.role_code=='end_user':
        if not branches or len(branch_tenants)!=1:
            raise HTTPException(400,'Assign staff to branches from exactly one retailer tenant.')
    if user.role.code=='super_admin' and data.role_code=='admin' and branches:
        raise HTTPException(400,'Create a new retailer without assigning branches owned by another tenant.')
    new=User(email=email,full_name=data.full_name,password_hash=hash_password(data.password),role_id=role.id,phone=data.phone,is_active=True,is_verified=False,parent_user_id=user.id if user.role.code!='super_admin' else None)
    db.add(new); db.flush()
    if data.role_code == "admin":
        new.retailer_id=new.id
        tenant=Tenant(id=new.id,owner_user_id=new.id,slug=unique_tenant_slug(db,new.full_name or new.email.split('@',1)[0]),display_name=(new.full_name or new.email)[:160],status='active')
        db.add(tenant); db.flush()
        new.tenant_id=tenant.id
    elif parent_tenant:
        new.retailer_id=parent_tenant.owner_user_id
        new.tenant_id=parent_tenant.id
    elif user.role.code == "super_admin" and data.role_code == "end_user":
        branch_tenants={row.tenant_id for row in branches}
        if len(branch_tenants)!=1 or None in branch_tenants:
            raise HTTPException(400,"Staff branches must belong to exactly one retailer tenant.")
        new.tenant_id=next(iter(branch_tenants))
        tenant=db.get(Tenant,new.tenant_id)
        if not tenant or tenant.status!="active":
            raise HTTPException(400,"Select branches from an active retailer tenant.")
        new.retailer_id=tenant.owner_user_id
    for b in branches: db.add(UserBranchAccess(user_id=new.id,branch_id=b.id))
    valid_permissions=set(db.scalars(select(Permission.code).where(Permission.code.in_(data.permission_codes))).all()) if data.permission_codes else set()
    if valid_permissions != set(data.permission_codes): raise HTTPException(400,'One or more permissions are invalid')
    if data.permission_codes:
        for code in set(data.permission_codes):
            perm=db.scalar(select(Permission).where(Permission.code==code)); db.add(UserPermission(user_id=new.id,permission_id=perm.id,granted=True))
    audit(db,user,'user.create','user',new.id,after={"email":email,"role":data.role_code,"branch_ids":data.branch_ids},request=request); db.commit()
    return {**user_out(new).model_dump(),"branch_ids":data.branch_ids,"is_verified":False}

@router.get('/users/{user_id}')
def get_user_profile(user_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_account_view(db,user)
    target=db.scalar(select(User).options(selectinload(User.role)).where(User.id==user_id))
    if not target or not account_in_retailer_scope(db,user,target):
        raise HTTPException(404,'Account not found')
    branch_rows=db.execute(
        select(UserBranchAccess.branch_id,Branch.name)
        .join(Branch,Branch.id==UserBranchAccess.branch_id)
        .where(UserBranchAccess.user_id==target.id)
    ).all()
    overrides=db.execute(
        select(Permission.code,Permission.description,UserPermission.granted)
        .join(UserPermission,UserPermission.permission_id==Permission.id)
        .where(UserPermission.user_id==target.id)
    ).all()
    role_permission_codes=set(db.scalars(
        select(Permission.code)
        .join(RolePermission,RolePermission.permission_id==Permission.id)
        .where(RolePermission.role_id==target.role_id)
    ).all())
    effective_permission_codes=set(role_permission_codes)
    for code, description, granted in overrides:
        if granted:
            effective_permission_codes.add(code)
        else:
            effective_permission_codes.discard(code)
    order_count=0
    last_order=None
    customer_addresses=[]
    if target.role.code=='customer':
        order_filters=[RetailOrder.user_id==target.id]
        if user.role.code!='super_admin':
            tenant=tenant_for_user(db,user)
            order_filters.append(or_(
                RetailOrder.tenant_id==tenant.id,
                and_(RetailOrder.tenant_id.is_(None),RetailOrder.retailer_id==tenant.owner_user_id),
            ))
            viewer_branches=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==user.id)).all())
            if user.role.code not in ('admin','super_admin') and viewer_branches:
                order_filters.append(or_(RetailOrder.branch_id.is_(None),RetailOrder.branch_id.in_(viewer_branches)))
        order_count=int(db.scalar(select(func.count(RetailOrder.id)).where(*order_filters)) or 0)
        last_order=db.scalar(select(RetailOrder.order_number).where(*order_filters).order_by(RetailOrder.created_at.desc()).limit(1))
        customer_addresses=[
            {key:getattr(address,key) for key in ('id','label','recipient_name','phone','line1','line2','city','state','pincode','country','is_default')}
            for address in db.scalars(select(CustomerAddress).where(CustomerAddress.user_id==target.id).order_by(CustomerAddress.is_default.desc(),CustomerAddress.created_at.desc())).all()
        ]
    return {
        **user_out(target).model_dump(),
        "phone":target.phone,
        "address_line1":target.address_line1,
        "address_line2":target.address_line2,
        "city":target.city,
        "state":target.state,
        "pincode":target.pincode,
        "country":target.country,
        "is_verified":target.is_verified,
        "created_at":target.created_at.isoformat() if target.created_at else None,
        "updated_at":target.updated_at.isoformat() if target.updated_at else None,
        "deleted_at":target.deleted_at.isoformat() if target.deleted_at else None,
        "deleted_by":target.deleted_by,
        "is_deleted":target.deleted_at is not None,
        "branch_ids":[row.branch_id for row in branch_rows],
        "branches":[{"id":row.branch_id,"name":row.name} for row in branch_rows],
        "permission_overrides":[{"code":row.code,"description":row.description,"granted":row.granted} for row in overrides],
        "role_permission_codes":sorted(role_permission_codes),
        "permission_codes":sorted(effective_permission_codes),
        "order_count":order_count,
        "last_order_number":last_order,
        "customer_addresses":customer_addresses,
    }


@router.patch('/users/{user_id}/addresses/{address_id}')
def update_customer_delivery_address(user_id:str,address_id:str,data:dict,request:Request,user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
    if not has_permission(db,user,'user.edit'):
        raise HTTPException(403,'Missing permission: user.edit')
    target=db.scalar(select(User).options(selectinload(User.role)).where(User.id==user_id))
    if not target or target.role.code!='customer' or target.deleted_at or not account_in_retailer_scope(db,user,target):
        raise HTTPException(404,'Customer account not found')
    address=db.scalar(select(CustomerAddress).where(CustomerAddress.id==address_id,CustomerAddress.user_id==target.id))
    if not address:
        raise HTTPException(404,'Customer delivery address not found')
    allowed={'label','recipient_name','phone','line1','line2','city','state','pincode','country','is_default'}
    if set(data)-allowed:
        raise HTTPException(400,'Unsupported delivery address field')
    for required in ('recipient_name','phone','line1','city','state','pincode'):
        value=data.get(required,getattr(address,required))
        if not str(value or '').strip():
            raise HTTPException(400,'Complete all required customer address fields')
    if data.get('is_default'):
        db.query(CustomerAddress).filter(
            CustomerAddress.user_id==target.id,
            CustomerAddress.id!=address.id,
        ).update({'is_default':False})
    for key,value in data.items():
        setattr(address,key,value.strip() if isinstance(value,str) else value)
    audit(db,user,'customer.address.update','user',target.id,after={'address_id':address.id},request=request)
    db.commit()
    db.refresh(address)
    return {key:getattr(address,key) for key in ('id','label','recipient_name','phone','line1','line2','city','state','pincode','country','is_default')}


@router.patch('/users/{user_id}')
def update_staff(user_id:str,data:StaffUpdateIn,request:Request,user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
    if not has_permission(db,user,'user.edit'):
        raise HTTPException(403,'Missing permission: user.edit')
    target=db.scalar(select(User).options(selectinload(User.role)).where(User.id==user_id))
    if not target or not account_in_retailer_scope(db,user,target) or target.role.code=='super_admin':
        raise HTTPException(404,'Account not found')
    if target.deleted_at:
        raise HTTPException(409,'Restore this account before editing it')
    payload=data.model_dump(exclude_unset=True)
    if 'permission_codes' in payload and user.role.code != 'super_admin':
        raise HTTPException(403,'Only Super Admin can manage platform permissions')
    before={
        "email":target.email,"full_name":target.full_name,"phone":target.phone,
        "role":target.role.code,"is_active":target.is_active,
        "city":target.city,"state":target.state,"pincode":target.pincode,
    }
    before_role_permissions=set(db.scalars(
        select(Permission.code)
        .join(RolePermission,RolePermission.permission_id==Permission.id)
        .where(RolePermission.role_id==target.role_id)
    ).all())
    before_effective_permissions=set(before_role_permissions)
    before_overrides=db.execute(
        select(Permission.code,UserPermission.granted)
        .join(UserPermission,UserPermission.permission_id==Permission.id)
        .where(UserPermission.user_id==target.id)
    ).all()
    for code, granted in before_overrides:
        if granted:
            before_effective_permissions.add(code)
        else:
            before_effective_permissions.discard(code)
    before["permission_codes"]=sorted(before_effective_permissions)
    if 'email' in payload and payload['email']:
        next_email=str(payload['email']).strip().lower()
        existing=db.scalar(select(User.id).where(User.email==next_email,User.id!=target.id))
        if existing:
            raise HTTPException(409,'This email address is already used by another account')
        if next_email!=target.email:
            target.email=next_email
            target.is_verified=False
            ended=datetime.now(timezone.utc)
            for session in db.scalars(select(UserSession).where(UserSession.user_id==target.id,UserSession.revoked_at.is_(None))).all():
                session.revoked_at=ended
                session.ended_at=ended
    if 'full_name' in payload and payload['full_name'] is not None:
        target.full_name=payload['full_name'].strip()
    if 'phone' in payload:
        target.phone=(payload['phone'] or '').strip() or None
    if 'role_code' in payload and payload['role_code']:
        next_role=payload['role_code']
        allowed=('end_user','customer') if user.role.code=='admin' else ('admin','end_user','customer')
        if next_role not in allowed:
            raise HTTPException(400,'You cannot assign that account type')
        if next_role=='admin' and user.role.code!='super_admin':
            raise HTTPException(403,'Only Super Admin can create retailer accounts')
        if user.role.code=='admin' and target.role.code=='admin':
            raise HTTPException(403,'Retailer accounts cannot change another retailer account type')
        role=db.scalar(select(Role).where(Role.code==next_role))
        if not role:
            raise HTTPException(400,'Invalid account type')
        if db.get(Tenant,target.id) and next_role!='admin':
            raise HTTPException(409,'This account owns a retailer tenant. Suspend or transfer the tenant before changing its role.')
        if next_role=='admin' and target.role.code!='admin':
            raise HTTPException(409,'Use Tenant Management → Convert existing account into retailer so the store profile and access are set up safely.')
        target.role=role
    for key in ('address_line1','address_line2','city','state','pincode','country'):
        if key in payload:
            setattr(target,key,(payload[key] or '').strip() or None)
    if 'is_active' in payload:
        if not has_permission(db,user,'user.disable'):
            raise HTTPException(403,'Missing permission: user.disable')
        target.is_active=payload['is_active']
        if not target.is_active:
            ended=datetime.now(timezone.utc)
            for session in db.scalars(select(UserSession).where(UserSession.user_id==target.id,UserSession.revoked_at.is_(None))).all():
                session.revoked_at=ended
                session.ended_at=ended
    if 'branch_ids' in payload:
        ids=payload['branch_ids'] or []
        found=db.scalars(select(Branch).where(Branch.id.in_(ids))).all() if ids else []
        if user.role.code=='admin':
            tenant=tenant_for_user(db,user)
            found=[branch for branch in found if branch.tenant_id==tenant.id or (branch.tenant_id is None and branch.retailer_id==tenant.owner_user_id)]
            if len(found)!=len(set(ids)):
                raise HTTPException(400,'One or more branches are outside your retailer tenant')
            for branch in found:
                if branch.tenant_id is None:
                    branch.tenant_id=tenant.id
        elif target.role.code in ('end_user','staff','manager') and target.tenant_id:
            found=[branch for branch in found if branch.tenant_id==target.tenant_id]
            if len(found)!=len(set(ids)):
                raise HTTPException(400,'Staff branch assignments must stay within their retailer tenant')
        elif target.role.code in ('end_user','staff','manager') and found:
            branch_tenants={branch.tenant_id for branch in found}
            if len(branch_tenants)!=1 or None in branch_tenants:
                raise HTTPException(400,'Staff must be assigned to branches from exactly one retailer tenant')
            target.tenant_id=next(iter(branch_tenants))
            tenant=db.get(Tenant,target.tenant_id)
            if not tenant or tenant.status!='active':
                raise HTTPException(400,'Staff must be assigned to an active retailer tenant')
            target.retailer_id=tenant.owner_user_id
        if len(found)!=len(set(ids)):
            raise HTTPException(400,'One or more branches are invalid')
        for old in db.scalars(select(UserBranchAccess).where(UserBranchAccess.user_id==target.id)).all():
            db.delete(old)
        for branch_id in ids:
            db.add(UserBranchAccess(user_id=target.id,branch_id=branch_id))
    if 'permission_codes' in payload:
        codes=set(payload['permission_codes'] or [])
        all_permissions=db.scalars(select(Permission)).all()
        permissions_by_code={permission.code:permission for permission in all_permissions}
        if not codes.issubset(permissions_by_code):
            raise HTTPException(400,'One or more permissions are invalid')
        assigned_role_id=target.role.id if target.role else target.role_id
        inherited_codes=set(db.scalars(
            select(Permission.code)
            .join(RolePermission,RolePermission.permission_id==Permission.id)
            .where(RolePermission.role_id==assigned_role_id)
        ).all())
        existing_overrides={
            override.permission_id:override
            for override in db.scalars(select(UserPermission).where(UserPermission.user_id==target.id)).all()
        }
        for permission in all_permissions:
            should_grant=permission.code in codes
            inherited=permission.code in inherited_codes
            existing=existing_overrides.get(permission.id)
            if should_grant == inherited:
                if existing:
                    db.delete(existing)
            elif existing:
                existing.granted=should_grant
            else:
                db.add(UserPermission(
                    user_id=target.id,
                    permission_id=permission.id,
                    granted=should_grant,
                ))
    audit(db,user,'user.update','user',target.id,before,payload,request)
    db.commit()
    db.refresh(target)
    return {
        **user_out(target).model_dump(),
        "phone":target.phone,
        "role":target.role.code,
        "branch_ids":list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==target.id)).all()),
        "is_verified":target.is_verified,
    }


@router.delete('/users/{user_id}')
def soft_delete_user(user_id:str,request:Request,user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
    if not has_permission(db,user,'user.disable'):
        raise HTTPException(403,'Missing permission: user.disable')
    target=db.scalar(select(User).options(selectinload(User.role)).where(User.id==user_id))
    if not target or target.role.code=='super_admin' or not account_in_retailer_scope(db,user,target):
        raise HTTPException(404,'Account not found')
    if target.id==user.id:
        raise HTTPException(400,'You cannot delete your own account')
    if target.deleted_at:
        return {"deleted":True,"already_deleted":True}
    now=datetime.now(timezone.utc)
    target.is_active_before_delete=target.is_active
    target.is_active=False
    target.deleted_at=now
    target.deleted_by=user.id
    for session in db.scalars(select(UserSession).where(UserSession.user_id==target.id,UserSession.revoked_at.is_(None))).all():
        session.revoked_at=now
        session.ended_at=now
    audit(db,user,'user.soft_delete','user',target.id,{"is_active":target.is_active_before_delete},{"deleted_at":now.isoformat()},request)
    db.commit()
    return {"deleted":True,"permanent":False,"message":"Account moved to deleted accounts. You can restore it later."}


@router.post('/users/{user_id}/restore')
def restore_user(user_id:str,request:Request,user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
    if not has_permission(db,user,'user.disable'):
        raise HTTPException(403,'Missing permission: user.disable')
    target=db.scalar(select(User).options(selectinload(User.role)).where(User.id==user_id))
    if not target or target.role.code=='super_admin' or not account_in_retailer_scope(db,user,target):
        raise HTTPException(404,'Account not found')
    if not target.deleted_at:
        raise HTTPException(409,'This account is not deleted')
    previous_active=target.is_active_before_delete
    target.is_active=bool(previous_active) if previous_active is not None else True
    target.deleted_at=None
    target.deleted_by=None
    target.is_active_before_delete=None
    audit(db,user,'user.restore','user',target.id,{"deleted":True},{"is_active":target.is_active},request)
    db.commit()
    return {"restored":True,"is_active":target.is_active,"message":"Account restored."}


@router.delete('/users/{user_id}/permanent')
def permanently_delete_user(user_id:str,request:Request,user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    if user.id==user_id:
        raise HTTPException(400,'You cannot permanently delete your own account')
    target=db.scalar(select(User).options(selectinload(User.role)).where(User.id==user_id))
    if not target or target.role.code=='super_admin':
        raise HTTPException(404,'Account not found')
    if db.scalar(select(User.id).where(or_(User.parent_user_id==target.id,User.retailer_id==target.id)).limit(1)):
        raise HTTPException(409,'This account owns or has linked staff/customer accounts. Remove or transfer those accounts first.')
    if db.scalar(select(Branch.id).where(Branch.retailer_id==target.id).limit(1)):
        raise HTTPException(409,'This retailer owns branches. Transfer or remove its branches before permanent deletion.')
    audit(db,user,'user.permanent_delete','user',target.id,{"email":target.email,"full_name":target.full_name,"role":target.role.code},{"permanently_deleted":True},request)
    db.delete(target)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,'This account has linked business or order history that must be retained. Soft-delete it instead.')
    return {"deleted":True,"permanent":True,"message":"Account permanently deleted."}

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
