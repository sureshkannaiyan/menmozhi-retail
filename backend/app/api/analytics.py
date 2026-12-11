from datetime import datetime, timezone, timedelta
import hmac, hashlib, requests, uuid
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from sqlalchemy import select, func, or_, and_
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.api.deps import allow_roles, current_user, has_permission
from app.services.payment_accounts import menmozhi_credentials, save_menmozhi_credentials, save_retailer_credentials, retailer_credentials
from app.services.webhook_events import event_identity, begin_webhook, finish_webhook
from app.models import BusinessSetting, User, UserSession, RetailOrder, RetailPayment, RetailRefund, RetailOrderItem, Product, TryOnJob, ClientServiceWallet, ClientCreditTransaction, ClientCreditPackage, ClientSubscription, ClientCreditPurchase, AIUsageRecord, AIPricingRule, RetailerAICreditSubscription
from app.services.device_analytics import DEVICE_TYPES, session_duration_seconds
from app.core.config import settings
from app.services.tenancy import tenant_for_user
router=APIRouter(tags=['Analytics, GST & AI Billing'])
STAFF=('admin','super_admin','manager','staff')
def d(v): return float(v or 0)

def report_access(user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code in STAFF or has_permission(db,user,"report.view"):
        return user
    raise HTTPException(403,"Missing permission: report.view")
def tenant_order_filters(db,user):
    if user.role.code == "super_admin":
        return []
    tenant=tenant_for_user(db,user)
    return [or_(
        RetailOrder.tenant_id==tenant.id,
        and_(RetailOrder.tenant_id.is_(None),RetailOrder.retailer_id==tenant.owner_user_id),
    )]


def tenant_tryon_filters(db,user,start,end):
    filters=[TryOnJob.created_at>=start,TryOnJob.created_at<end]
    if user.role.code == "super_admin":
        return filters
    tenant=tenant_for_user(db,user)
    tenant_products=select(Product.id).where(Product.tenant_id==tenant.id)
    tenant_users=select(User.id).where(User.tenant_id==tenant.id)
    filters.append(or_(
        and_(TryOnJob.product_id.is_not(None),TryOnJob.product_id.in_(tenant_products)),
        and_(TryOnJob.product_id.is_(None),TryOnJob.shopper_id.in_(tenant_users)),
    ))
    return filters


def bounds(start,end):
    try: a=datetime.fromisoformat(start).replace(tzinfo=timezone.utc) if start else datetime.now(timezone.utc)-timedelta(days=30); b=datetime.fromisoformat(end).replace(tzinfo=timezone.utc)+timedelta(days=1) if end else datetime.now(timezone.utc)+timedelta(seconds=1)
    except ValueError: raise HTTPException(400,'Dates must be ISO format YYYY-MM-DD')
    if b<=a: raise HTTPException(400,'End date must be after start date')
    return a,b

@router.get('/analytics/overview')
def overview(start:str|None=None,end:str|None=None,user:User=Depends(report_access),db:Session=Depends(get_db)):
    a,b=bounds(start,end)
    order_filters=tenant_order_filters(db,user)
    time_filters=[RetailOrder.created_at>=a,RetailOrder.created_at<b,*order_filters]
    orders=db.scalars(select(RetailOrder).where(*time_filters)).all()
    paid_orders=[o for o in orders if o.payment_status=='paid']
    refunds_query=select(func.coalesce(func.sum(RetailRefund.amount),0)).join(
        RetailPayment,RetailRefund.payment_id==RetailPayment.id
    ).join(RetailOrder,RetailPayment.order_id==RetailOrder.id).where(
        RetailOrder.created_at>=a,RetailOrder.created_at<b,
        RetailRefund.status=='processed',*order_filters
    )
    refunds=db.scalar(refunds_query) or 0
    customer_count_query=select(func.count(func.distinct(RetailOrder.user_id))).where(*time_filters)
    customers=db.scalar(customer_count_query) or 0
    tryon_filters=tenant_tryon_filters(db,user,a,b)
    tryon_success=db.scalar(select(func.count()).select_from(TryOnJob).where(TryOnJob.status=='succeeded',*tryon_filters)) or 0
    tryon_failed=db.scalar(select(func.count()).select_from(TryOnJob).where(TryOnJob.status=='failed',*tryon_filters)) or 0
    return {
        'period':{'start':a.isoformat(),'end':b.isoformat()},
        'orders':len(orders),
        'paid_orders':len(paid_orders),
        'pending_orders':sum(1 for o in orders if o.payment_status!='paid'),
        'sales_gross':round(sum(d(o.total) for o in paid_orders),2),
        'refunds':round(d(refunds),2),
        'sales_net':round(sum(d(o.total) for o in paid_orders)-d(refunds),2),
        'customers':customers,
        'tryon_success':tryon_success,
        'tryon_failed':tryon_failed,
    }


@router.get('/analytics/visitors')
def visitor_trend(start:str|None=None,end:str|None=None,device_type:str|None=None,
                  page:int=1,page_size:int=25,
                  user:User=Depends(current_user),db:Session=Depends(get_db)):
    """Tenant-scoped session visitor trend and device/login details."""
    if user.role.code not in ("admin","super_admin"):
        raise HTTPException(403,"Visitor analytics is available to Super Admin and retailer Admin accounts only")
    a,b=bounds(start,end)
    page=max(1,page)
    page_size=min(100,max(1,page_size))
    filters=[UserSession.created_at>=a,UserSession.created_at<b]
    if user.role.code!="super_admin":
        tenant=tenant_for_user(db,user)
        filters.append(User.tenant_id==tenant.id)
    normalized=None
    if device_type:
        normalized=device_type.strip().lower().replace("-","_")
        if normalized not in DEVICE_TYPES:
            raise HTTPException(400,"Device type must be desktop, mobile, tablet, smart_tv or kiosk")
        filters.append(UserSession.device_type==normalized)
    session_query=select(UserSession).join(User,User.id==UserSession.user_id).where(*filters)
    query=select(UserSession,User).join(User,User.id==UserSession.user_id).where(*filters)
    total=int(db.scalar(select(func.count(UserSession.id)).join(User,User.id==UserSession.user_id).where(*filters)) or 0)
    unique_users=int(db.scalar(select(func.count(func.distinct(UserSession.user_id))).join(User,User.id==UserSession.user_id).where(*filters)) or 0)
    now=datetime.now(timezone.utc)
    active_cutoff=now-timedelta(minutes=5)
    active_filters=filters+[UserSession.revoked_at.is_(None),UserSession.expires_at>now,UserSession.last_seen_at>active_cutoff]
    active_count=int(db.scalar(select(func.count(UserSession.id)).join(User,User.id==UserSession.user_id).where(*active_filters)) or 0)
    trend_rows=db.execute(
        select(func.date(UserSession.created_at),func.count(UserSession.id))
        .join(User,User.id==UserSession.user_id).where(*filters)
        .group_by(func.date(UserSession.created_at))
        .order_by(func.date(UserSession.created_at))
    ).all()
    device_rows=db.execute(
        select(UserSession.device_type,func.count(UserSession.id))
        .join(User,User.id==UserSession.user_id).where(*filters)
        .group_by(UserSession.device_type)
    ).all()
    rows=db.execute(query.order_by(UserSession.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
    items=[]
    for session,visitor in rows:
        is_active=(session.revoked_at is None and session.expires_at>now and session.last_seen_at>active_cutoff)
        ended=session.ended_at or session.revoked_at
        duration=session_duration_seconds(
            session.created_at,session.last_seen_at,ended_at=ended,now=now,active=is_active
        )
        items.append({
            "session_id":session.id,
            "user_id":visitor.id,
            "name":visitor.full_name,
            "email":visitor.email,
            "role":visitor.role.code,
            "device":session.device,
            "device_type":session.device_type or "desktop",
            "ip_address":session.ip_address,
            "user_agent":session.user_agent,
            "login_at":session.created_at,
            "last_seen_at":session.last_seen_at,
            "logout_at":session.ended_at or session.revoked_at,
            "duration_seconds":duration,
            "is_active":is_active,
        })
    return {
        "period":{"start":a.isoformat(),"end":b.isoformat()},
        "total_sessions":total,
        "active_sessions":active_count,
        "unique_users":unique_users,
        "trend":[{"date":str(day),"sessions":int(count)} for day,count in trend_rows],
        "device_breakdown":[{"device_type":kind or "desktop","sessions":int(count)} for kind,count in device_rows],
        "items":items,
        "page":page,
        "page_size":page_size,
        "pages":(total+page_size-1)//page_size,
        "privacy_note":"IP addresses are visible only to Super Admin and retailer Admin users.",
    }


@router.get('/reports/gst-summary')
def gst_summary(start:str|None=None,end:str|None=None,user:User=Depends(report_access),db:Session=Depends(get_db)):
    a,b=bounds(start,end); filters=tenant_order_filters(db,user); rows=db.execute(select(RetailOrderItem.tax_rate,func.sum(RetailOrderItem.quantity),func.sum(RetailOrderItem.tax_amount),func.sum(RetailOrderItem.line_total)).join(RetailOrder,RetailOrderItem.order_id==RetailOrder.id).where(RetailOrder.created_at>=a,RetailOrder.created_at<b,RetailOrder.payment_status=='paid',*filters).group_by(RetailOrderItem.tax_rate).order_by(RetailOrderItem.tax_rate)).all()
    return {'period':{'start':a.isoformat(),'end':b.isoformat()},'basis':'Paid orders; tax values are taken from stored order-item snapshots. Validate statutory GST reporting against GSTIN, place-of-supply and credit-note records.','slabs':[{'tax_rate':float(r[0]),'quantity':int(r[1] or 0),'tax_amount':round(d(r[2]),2),'line_total':round(d(r[3]),2)} for r in rows]}

@router.get('/reports/products')
def product_report(start:str|None=None,end:str|None=None,user:User=Depends(report_access),db:Session=Depends(get_db)):
    a,b=bounds(start,end); filters=tenant_order_filters(db,user); rows=db.execute(select(RetailOrderItem.product_id,RetailOrderItem.product_name,func.sum(RetailOrderItem.quantity),func.sum(RetailOrderItem.line_total)).join(RetailOrder,RetailOrderItem.order_id==RetailOrder.id).where(RetailOrder.created_at>=a,RetailOrder.created_at<b,RetailOrder.payment_status=='paid',*filters).group_by(RetailOrderItem.product_id,RetailOrderItem.product_name).order_by(func.sum(RetailOrderItem.quantity).desc()).limit(100)).all()
    return {'items':[{'product_id':r[0],'name':r[1],'units':int(r[2] or 0),'sales':round(d(r[3]),2)} for r in rows]}

@router.get('/billing/wallet')
def wallet(user:User=Depends(report_access),db:Session=Depends(get_db)):
    w=db.scalar(select(ClientServiceWallet).order_by(ClientServiceWallet.updated_at.desc()))
    if not w:return {'wallet':None,'transactions':[]}
    tx=db.scalars(select(ClientCreditTransaction).where(ClientCreditTransaction.wallet_id==w.id).order_by(ClientCreditTransaction.created_at.desc()).limit(100)).all()
    return {'wallet':{'id':w.id,'balance':d(w.balance),'monthly_allocation':d(w.monthly_allocation),'spending_limit':d(w.spending_limit),'currency':w.currency},'transactions':[{'id':t.id,'amount':d(t.amount),'balance_after':d(t.balance_after),'kind':t.kind,'reference':t.reference,'description':t.description,'created_at':t.created_at} for t in tx]}

@router.post('/billing/packages')
def create_package(payload:dict,user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    credits=Decimal(str(payload.get('credits',0))); price=Decimal(str(payload.get('price',0))); code=str(payload.get('code','')).strip().upper()
    if not code or credits<=0 or price<0: raise HTTPException(400,'Package code, positive credits and non-negative price are required')
    if db.scalar(select(ClientCreditPackage).where(ClientCreditPackage.code==code)): raise HTTPException(409,'Package code already exists')
    x=ClientCreditPackage(code=code,name=str(payload.get('name',code)),credits=credits,price=price,currency='INR',validity_days=payload.get('validity_days'));db.add(x);db.commit();return {'id':x.id,'code':x.code,'credits':d(x.credits),'price':d(x.price)}

@router.get('/billing/packages')
def list_packages(user:User=Depends(allow_roles(*STAFF)),db:Session=Depends(get_db)):
    return {'items':[{'id':x.id,'code':x.code,'name':x.name,'credits':d(x.credits),'price':d(x.price),'currency':x.currency,'validity_days':x.validity_days,'is_active':x.is_active} for x in db.scalars(select(ClientCreditPackage).order_by(ClientCreditPackage.price)).all()]}



@router.get('/billing/razorpay/config')
def get_retailer_gateway(user:User=Depends(allow_roles('admin')),db:Session=Depends(get_db)):
    tenant_id=user.retailer_id or user.id
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key==f'retailer_razorpay:{tenant_id}'))
    v=row.value if row else {}
    return {'configured':bool(v.get('key_id')),'key_id':v.get('key_id',''),'mode':v.get('mode'),'api_base_url':v.get('api_base_url','https://api.razorpay.com'),'secret_configured':bool(v.get('key_secret_enc')),'webhook_configured':bool(v.get('webhook_secret_enc'))}

@router.put('/billing/razorpay/config')
def set_retailer_gateway(payload:dict,user:User=Depends(allow_roles('admin')),db:Session=Depends(get_db)):
    tenant_id=user.retailer_id or user.id
    save_retailer_credentials(db,str(payload.get('key_id','')),str(payload.get('key_secret','')),str(payload.get('webhook_secret','')),
        retailer_id=tenant_id,mode=str(payload.get('mode') or ''),api_base_url=str(payload.get('api_base_url') or 'https://api.razorpay.com'))
    return {'saved':True,'message':'Retailer Razorpay credentials encrypted and saved'}

@router.get('/billing/platform-razorpay/config')
def get_platform_gateway(user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='menmozhi_razorpay'))
    v=row.value if row else {}
    return {'configured':bool(v.get('key_id')),'key_id':v.get('key_id',''),'mode':v.get('mode'),'api_base_url':v.get('api_base_url','https://api.razorpay.com'),'secret_configured':bool(v.get('key_secret_enc')),'webhook_configured':bool(v.get('webhook_secret_enc'))}

@router.put('/billing/platform-razorpay/config')
def set_platform_gateway(payload:dict,user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    save_menmozhi_credentials(db,str(payload.get('key_id','')),str(payload.get('key_secret','')),str(payload.get('webhook_secret','')),
        mode=str(payload.get('mode') or ''),api_base_url=str(payload.get('api_base_url') or 'https://api.razorpay.com'))
    return {'saved':True,'message':'Menmozhi platform Razorpay credentials encrypted and saved'}

@router.get('/billing/ai-image-pricing')
def get_ai_image_pricing(user:User=Depends(allow_roles(*STAFF)),db:Session=Depends(get_db)):
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='ai_image_pricing'))
    v=row.value if row else {}
    return {'model':v.get('model') or settings.OPENAI_IMAGE_MODEL,'input_image_price':str(v.get('input_image_price','1.30')),
        'output_image_price':str(v.get('output_image_price','5.00')),'gst_rate':str(v.get('gst_rate','0.18')),'currency':'INR'}

@router.put('/billing/ai-image-pricing')
def set_ai_image_pricing(payload:dict,user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    try:
        input_price=Decimal(str(payload.get('input_image_price')))
        output_price=Decimal(str(payload.get('output_image_price')))
        gst_rate=Decimal(str(payload.get('gst_rate','0.18')))
    except Exception:
        raise HTTPException(400,'Enter valid INR input/output prices and GST rate')
    if min(input_price,output_price,gst_rate)<0 or gst_rate>1:
        raise HTTPException(400,'Image prices must be non-negative and GST rate must be between 0 and 1')
    model=str(payload.get('model') or settings.OPENAI_IMAGE_MODEL).strip()
    if not model or len(model)>120:
        raise HTTPException(400,'A valid image model name is required')
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='ai_image_pricing'))
    if row is None:
        row=BusinessSetting(key='ai_image_pricing',value={});db.add(row)
    row.value={'model':model,'input_image_price':str(input_price.quantize(Decimal('0.01'))),
        'output_image_price':str(output_price.quantize(Decimal('0.01'))),'gst_rate':str(gst_rate)}
    db.commit()
    return {'saved':True,'model':model,'input_image_price':row.value['input_image_price'],
        'output_image_price':row.value['output_image_price'],'gst_rate':row.value['gst_rate'],'currency':'INR'}

@router.get('/billing/ai-subscription')
def get_ai_subscription(user:User=Depends(allow_roles('admin')),db:Session=Depends(get_db)):
    row=db.scalar(select(RetailerAICreditSubscription).where(RetailerAICreditSubscription.owner_user_id==user.id))
    return {'opted_in':bool(row and row.status in ('authenticated','active')),
        'status':row.status if row else 'not_subscribed','monthly_fee':'499.00',
        'subscription_id':row.razorpay_subscription_id if row else None,
        'next_charge_at':row.next_charge_at if row else None}

@router.post('/billing/ai-subscription/checkout')
def create_ai_subscription(user:User=Depends(allow_roles('admin')),db:Session=Depends(get_db)):
    from datetime import datetime, timezone
    existing=db.scalar(select(RetailerAICreditSubscription).where(RetailerAICreditSubscription.owner_user_id==user.id))
    if existing and existing.status in ('authenticated','active'):
        raise HTTPException(409,'Your retailer AI-credit subscription is already active')
    creds=menmozhi_credentials(db)
    if creds['mode']=='live' and settings.APP_ENV.lower()!='production':
        raise HTTPException(503,'Live subscription checkout requires APP_ENV=production')
    # Reuse the platform's plan id where available, creating a monthly INR 499 plan once.
    plan_row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='menmozhi_ai_499_plan'))
    plan_id=(plan_row.value or {}).get('plan_id') if plan_row else None
    try:
        if not plan_id:
            plan_response=requests.post(f"{creds['api_base_url']}/v1/plans",
                auth=(creds['key_id'],creds['key_secret']),
                json={'period':'monthly','interval':1,'item':{'name':'Menmozhi Retailer AI Credits Subscription','amount':49900,'currency':'INR','description':'Monthly retailer AI-credit subscription'}},
                timeout=20)
            plan_response.raise_for_status()
            plan_id=plan_response.json()['id']
            if plan_row is None: plan_row=BusinessSetting(key='menmozhi_ai_499_plan',value={});db.add(plan_row)
            plan_row.value={'plan_id':plan_id,'monthly_fee':'499.00'}
            db.flush()
        sub_response=requests.post(f"{creds['api_base_url']}/v1/subscriptions",
            auth=(creds['key_id'],creds['key_secret']),
            json={'plan_id':plan_id,'total_count':120,'customer_notify':1,
                  'notes':{'purpose':'menmozhi_retailer_ai_subscription','owner_user_id':user.id,'owner_email':user.email}},
            timeout=20)
        sub_response.raise_for_status()
        sub=sub_response.json()
    except Exception:
        db.rollback()
        raise HTTPException(502,'Unable to create the Menmozhi monthly subscription. No subscription was activated.')
    row=existing or RetailerAICreditSubscription(owner_user_id=user.id,razorpay_plan_id=plan_id,
        razorpay_subscription_id=sub['id'],status='created',monthly_fee=Decimal('499.00'))
    row.razorpay_plan_id=plan_id;row.razorpay_subscription_id=sub['id'];row.status=sub.get('status','created')
    db.add(row);db.commit()
    return {'subscription_id':sub['id'],'short_url':sub.get('short_url'),'status':row.status,
        'monthly_fee':'499.00','currency':'INR','razorpay':{'key_id':creds['key_id'],'subscription_id':sub['id'],
        'name':'Menmozhi Technologies Pvt Ltd','description':'Retailer AI credits - ₹499/month','mode':creds['mode']}}

@router.post('/billing/ai-subscription/verify')
def verify_ai_subscription(payload:dict,user:User=Depends(allow_roles('admin')),db:Session=Depends(get_db)):
    subscription_id=str(payload.get('subscription_id') or '')
    row=db.scalar(select(RetailerAICreditSubscription).where(
        RetailerAICreditSubscription.owner_user_id==user.id,
        RetailerAICreditSubscription.razorpay_subscription_id==subscription_id).with_for_update())
    if not row: raise HTTPException(404,'Subscription was not created for this retailer account')
    creds=menmozhi_credentials(db)
    try:
        response=requests.get(f"{creds['api_base_url']}/v1/subscriptions/{subscription_id}",
            auth=(creds['key_id'],creds['key_secret']),timeout=15)
        response.raise_for_status();remote=response.json()
    except Exception:
        raise HTTPException(502,'Unable to verify the subscription with Menmozhi Razorpay')
    if remote.get('plan_id')!=row.razorpay_plan_id:
        raise HTTPException(409,'Razorpay subscription plan does not match the configured ₹499 monthly plan')
    status=str(remote.get('status') or 'created')
    row.status=status
    row.current_start_at=datetime.fromtimestamp(remote['current_start'],timezone.utc) if remote.get('current_start') else None
    row.current_end_at=datetime.fromtimestamp(remote['current_end'],timezone.utc) if remote.get('current_end') else None
    row.next_charge_at=datetime.fromtimestamp(remote['charge_at'],timezone.utc) if remote.get('charge_at') else None
    if status in ('authenticated','active') and not row.activated_at: row.activated_at=datetime.now(timezone.utc)
    db.commit()
    return {'verified':status in ('authenticated','active'),'status':status,'monthly_fee':'499.00','next_charge_at':row.next_charge_at}

@router.post('/billing/ai-subscription/webhook')
async def ai_subscription_webhook(request:Request,db:Session=Depends(get_db),signature:str|None=Header(None,alias='X-Razorpay-Signature')):
    creds=menmozhi_credentials(db)
    raw=await request.body()
    secret=creds.get('webhook_secret')
    expected=hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest() if secret else ''
    if not signature or not expected or not hmac.compare_digest(expected,signature):
        raise HTTPException(400,'Invalid Menmozhi subscription webhook signature')
    try: event=__import__('json').loads(raw.decode('utf-8'))
    except Exception: raise HTTPException(400,'Invalid Razorpay webhook payload')
    event_type=str(event.get('event') or '')
    entity=((event.get('payload') or {}).get('subscription') or {}).get('entity') or {}
    subscription_id=str(entity.get('id') or '')
    if not subscription_id: return {'received':True,'matched':False}
    row=db.scalar(select(RetailerAICreditSubscription).where(
        RetailerAICreditSubscription.razorpay_subscription_id==subscription_id).with_for_update())
    if not row: return {'received':True,'matched':False}
    status_map={'subscription.activated':'active','subscription.charged':'active',
        'subscription.authenticated':'authenticated','subscription.halted':'halted',
        'subscription.cancelled':'cancelled','subscription.completed':'completed'}
    if event_type in status_map:
        row.status=status_map[event_type]
        if row.status=='active' and not row.activated_at:
            row.activated_at=datetime.now(timezone.utc)
        if row.status=='cancelled': row.cancelled_at=datetime.now(timezone.utc)
        db.commit()
    return {'received':True,'matched':True,'status':row.status}

@router.post('/billing/credits/checkout')
def buy_client_credits(payload:dict,user:User=Depends(allow_roles('admin')),db:Session=Depends(get_db)):
    package=db.scalar(select(ClientCreditPackage).where(ClientCreditPackage.id==payload.get('package_id'),ClientCreditPackage.is_active.is_(True)))
    if not package: raise HTTPException(404,'Active credit package not found')
    if Decimal(str(package.price))<=0: raise HTTPException(400,'Paid credit packages must have a positive price')
    creds=menmozhi_credentials(db)
    wallet=db.scalar(select(ClientServiceWallet).with_for_update().order_by(ClientServiceWallet.updated_at.desc()))
    if not wallet: wallet=ClientServiceWallet(balance=0); db.add(wallet); db.flush()
    receipt='MMZHIT-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+__import__('uuid').uuid4().hex[:10]
    try:
        response=requests.post(f'{creds["api_base_url"]}/v1/orders',auth=(creds['key_id'],creds['key_secret']),json={'amount':int(Decimal(str(package.price))*100),'currency':package.currency,'receipt':receipt,'notes':{'purpose':'menmozhi_hit_credit_purchase','package_id':package.id}},timeout=20); response.raise_for_status(); gateway=response.json()
    except Exception: raise HTTPException(502,'Unable to create Menmozhi payment order')
    purchase=ClientCreditPurchase(package_id=package.id,wallet_id=wallet.id,gateway_order_id=gateway['id'],amount=package.price,credits=package.credits,status='created'); db.add(purchase); db.commit()
    return {'purchase_id':purchase.id,'razorpay':{'key_id':creds['key_id'],'order_id':gateway['id'],'amount':gateway['amount'],'currency':gateway['currency'],'name':'Menmozhi Technologies Pvt Ltd','description':f'{package.name} - usage hits'}}

@router.post('/billing/credits/verify')
def verify_client_credit_purchase(payload:dict,user:User=Depends(allow_roles('admin')),db:Session=Depends(get_db)):
    purchase=db.scalar(select(ClientCreditPurchase).where(ClientCreditPurchase.id==payload.get('purchase_id')).with_for_update())
    if not purchase: raise HTTPException(404,'Credit purchase not found')
    if purchase.status=='paid': return {'verified':True,'already_credited':True,'credits_added':d(purchase.credits)}
    creds=menmozhi_credentials(db); payment_id=str(payload.get('razorpay_payment_id',''))
    signature=hmac.new(creds['key_secret'].encode(),f"{purchase.gateway_order_id}|{payment_id}".encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature,str(payload.get('razorpay_signature',''))): raise HTTPException(400,'Menmozhi payment signature verification failed')
    try:
        response=requests.get(f'{creds["api_base_url"]}/v1/payments/{payment_id}',auth=(creds['key_id'],creds['key_secret']),timeout=15); response.raise_for_status(); gp=response.json()
    except Exception: raise HTTPException(502,'Unable to reconcile Menmozhi payment; credits were not added')
    if gp.get('order_id')!=purchase.gateway_order_id or int(gp.get('amount',-1))!=int(Decimal(str(purchase.amount))*100) or gp.get('currency')!='INR' or gp.get('status')!='captured': raise HTTPException(409,'Payment is not captured or does not match the credit purchase')
    wallet=db.scalar(select(ClientServiceWallet).where(ClientServiceWallet.id==purchase.wallet_id).with_for_update())
    wallet.balance=Decimal(str(wallet.balance))+Decimal(str(purchase.credits)); purchase.gateway_payment_id=payment_id; purchase.status='paid'
    db.add(ClientCreditTransaction(wallet_id=wallet.id,amount=purchase.credits,balance_after=wallet.balance,kind='purchase',reference=payment_id,description='Razorpay hit-credit purchase from Menmozhi Technologies'))
    db.commit(); return {'verified':True,'credits_added':d(purchase.credits),'wallet_balance':d(wallet.balance)}



@router.post('/billing/credits/webhook')
async def menmozhi_credit_webhook(request:Request,db:Session=Depends(get_db),signature:str|None=Header(None,alias='X-Razorpay-Signature')):
    """Idempotently credit hit purchases from Menmozhi Razorpay captured-payment webhooks."""
    creds=menmozhi_credentials(db)
    secret=creds.get('webhook_secret')
    if not secret or not signature:
        raise HTTPException(400,'Menmozhi Razorpay webhook secret/signature is not configured')
    body=await request.body()
    expected=hmac.new(secret.encode(),body,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,signature):
        raise HTTPException(400,'Invalid Menmozhi Razorpay webhook signature')
    try:
        event=__import__('json').loads(body.decode('utf-8'))
    except Exception:
        raise HTTPException(400,'Invalid webhook payload')
    event_type=str(event.get('event') or 'unknown')
    event_id,digest=event_identity(body,request.headers.get('X-Razorpay-Event-Id'))
    ledger,duplicate=begin_webhook(db,'razorpay_menmozhi',event_id,event_type,digest)
    if duplicate:
        return {'received':True,'duplicate':True}
    if event_type != 'payment.captured':
        finish_webhook(db,ledger,'ignored')
        return {'received':True,'ignored':True}
    entity=(event.get('payload',{}).get('payment',{}).get('entity') or event.get('payload',{}).get('order',{}).get('entity') or {})
    order_id=entity.get('order_id')
    if not order_id:
        finish_webhook(db,ledger,'ignored','No payment order ID')
        return {'received':True,'ignored':True,'reason':'No payment order ID'}
    purchase=db.scalar(select(ClientCreditPurchase).where(ClientCreditPurchase.gateway_order_id==order_id).with_for_update())
    if not purchase:
        finish_webhook(db,ledger,'ignored','Not a Menmozhi hit-credit purchase')
        return {'received':True,'ignored':True,'reason':'Not a Menmozhi hit-credit purchase'}
    if purchase.status=='paid':
        finish_webhook(db,ledger,'processed')
        return {'received':True,'already_credited':True}
    payment_id=entity.get('id')
    if not payment_id or entity.get('status')!='captured':
        finish_webhook(db,ledger,'ignored','Payment is not captured')
        return {'received':True,'ignored':True,'reason':'Payment is not captured'}
    expected_amount=int(Decimal(str(purchase.amount))*100)
    if int(entity.get('amount',-1))!=expected_amount or entity.get('currency')!='INR':
        finish_webhook(db,ledger,'failed','Payment amount or currency does not match the hit purchase')
        raise HTTPException(409,'Webhook payment amount or currency does not match the hit purchase')
    wallet=db.scalar(select(ClientServiceWallet).where(ClientServiceWallet.id==purchase.wallet_id).with_for_update())
    if not wallet:
        finish_webhook(db,ledger,'failed','Hit-credit wallet not found')
        raise HTTPException(409,'Hit-credit wallet not found')
    wallet.balance=Decimal(str(wallet.balance))+Decimal(str(purchase.credits))
    purchase.gateway_payment_id=payment_id; purchase.status='paid'
    db.add(ClientCreditTransaction(wallet_id=wallet.id,amount=purchase.credits,balance_after=wallet.balance,kind='purchase',reference=payment_id,description='Razorpay hit-credit purchase from Menmozhi Technologies'))
    db.commit()
    finish_webhook(db,ledger,'processed')
    return {'received':True,'credited':True,'credits_added':d(purchase.credits)}

@router.post('/billing/subscriptions')
def set_subscription(payload:dict,user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    x=ClientSubscription(plan_name=str(payload.get('plan_name','')).strip(),monthly_fee=Decimal(str(payload.get('monthly_fee',0))),monthly_credits=Decimal(str(payload.get('monthly_credits',0))),billing_day=int(payload.get('billing_day',1)),auto_renew_authorised=False)
    if not x.plan_name or x.monthly_fee<0 or x.monthly_credits<0 or not 1<=x.billing_day<=28: raise HTTPException(400,'Invalid plan details')
    db.add(x);db.commit();return {'id':x.id,'plan_name':x.plan_name,'monthly_fee':d(x.monthly_fee),'monthly_credits':d(x.monthly_credits),'status':x.status,'auto_renew_authorised':False}

@router.get('/billing/subscriptions')
def subscriptions(user:User=Depends(allow_roles(*STAFF)),db:Session=Depends(get_db)):
    return {'items':[{'id':x.id,'plan_name':x.plan_name,'monthly_fee':d(x.monthly_fee),'monthly_credits':d(x.monthly_credits),'status':x.status,'next_renewal_at':x.next_renewal_at,'auto_renew_authorised':x.auto_renew_authorised} for x in db.scalars(select(ClientSubscription).order_by(ClientSubscription.created_at.desc())).all()]}

@router.post('/ai-usage/records')
def record_ai_usage(payload:dict,user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    job_id=payload.get('job_id')
    if job_id and db.scalar(select(AIUsageRecord).where(AIUsageRecord.job_id==job_id)): return {'status':'already_recorded'}
    usd=Decimal(str(payload.get('provider_cost_usd',0))); fx=Decimal(str(payload.get('usd_inr_rate',0))); markup=Decimal(str(payload.get('markup_percent',0)))
    if min(usd,fx,markup)<0: raise HTTPException(400,'Costs, exchange rate and markup cannot be negative')
    inr=usd*fx; charge=(inr*(Decimal(1)+markup/Decimal(100))).quantize(Decimal('0.01'))
    x=AIUsageRecord(job_id=job_id,provider=payload.get('provider','openai'),project_code=payload.get('project_code'),model=payload.get('model','unknown'),modality=payload.get('modality','image'),input_units=payload.get('input_units'),output_units=payload.get('output_units'),provider_cost_usd=usd,usd_inr_rate=fx,provider_cost_inr=inr,customer_charge_inr=charge,markup_percent=markup,pricing_version=payload.get('pricing_version','v1'),status=payload.get('status','recorded'),latency_ms=payload.get('latency_ms'),usage_metadata=payload.get('usage_metadata'))
    db.add(x);db.commit();return {'id':x.id,'provider_cost_inr':str(inr),'customer_charge_inr':str(charge)}

@router.get('/ai-usage/summary')
def ai_summary(start:str|None=None,end:str|None=None,user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    a,b=bounds(start,end); rows=db.scalars(select(AIUsageRecord).where(AIUsageRecord.occurred_at>=a,AIUsageRecord.occurred_at<b)).all()
    cost=sum(d(x.provider_cost_inr) for x in rows); revenue=sum(d(x.customer_charge_inr) for x in rows)
    return {'period':{'start':a.isoformat(),'end':b.isoformat()},'requests':len(rows),'provider_cost_usd':round(sum(d(x.provider_cost_usd) for x in rows),6),'provider_cost_inr':round(cost,4),'customer_charge_inr':round(revenue,2),'gross_margin_inr':round(revenue-cost,2),'by_model':[{ 'model':m,'requests':sum(1 for x in rows if x.model==m),'provider_cost_inr':round(sum(d(x.provider_cost_inr) for x in rows if x.model==m),4),'customer_charge_inr':round(sum(d(x.customer_charge_inr) for x in rows if x.model==m),2)} for m in sorted({x.model for x in rows})]}

@router.get('/ai-pricing')
def list_pricing(user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    return {'items':[{'id':x.id,'provider':x.provider,'model':x.model,'modality':x.modality,'input_rate_per_million_usd':d(x.input_rate_per_million_usd),'output_rate_per_million_usd':d(x.output_rate_per_million_usd),'markup_percent':d(x.markup_percent),'usd_inr_rate':d(x.usd_inr_rate),'version':x.version,'effective_from':x.effective_from,'is_active':x.is_active} for x in db.scalars(select(AIPricingRule).order_by(AIPricingRule.effective_from.desc())).all()]}

@router.post('/ai-pricing')
def create_pricing(payload:dict,user:User=Depends(allow_roles('super_admin')),db:Session=Depends(get_db)):
    x=AIPricingRule(provider=payload.get('provider','openai'),model=str(payload.get('model','')).strip(),modality=payload.get('modality','image'),input_rate_per_million_usd=payload.get('input_rate_per_million_usd',0),output_rate_per_million_usd=payload.get('output_rate_per_million_usd',0),markup_percent=payload.get('markup_percent',0),usd_inr_rate=payload.get('usd_inr_rate',0),version=payload.get('version','v1'))
    if not x.model: raise HTTPException(400,'Model is required')
    db.add(x);db.commit();return {'id':x.id,'model':x.model,'version':x.version}
