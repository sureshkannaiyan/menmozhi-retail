from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.api.deps import current_user, has_permission
from app.models import User, CRMLead, CRMActivity, CustomerCommunicationPreference, CommunicationTemplate, CommunicationLog, AutomationRule, RetailOrder, TryOnJob, WishlistItem, ShoppingCartItem
router=APIRouter(prefix="/crm",tags=["CRM & Communications"])
STAGES=["New","Contacted","Interested","Follow-up","Converted","Lost","Not Interested","On Hold"]
SOURCES=["website","kiosk","whatsapp","phone","vto","social_media","physical_showroom"]
def crm_staff(user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code in ("admin","super_admin","manager","staff") or has_permission(db,user,"crm.manage"):
        return user
    raise HTTPException(403,"CRM access requires the crm.manage permission")
def lead_out(x,db=None):
    assignee=db.get(User,x.assigned_to) if db and x.assigned_to else None
    return {"id":x.id,"customer_id":x.customer_id,"name":x.name,"email":x.email,"phone":x.phone,
            "source":x.source,"stage":x.stage,"assigned_to":x.assigned_to,
            "assigned_to_name":assignee.full_name if assignee else None,
            "notes":x.notes,"next_followup_at":x.next_followup_at,"created_at":x.created_at}
@router.get("/leads")
def leads(q:str|None=None,stage:str|None=None,limit:int=50,offset:int=0,user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 stmt=select(CRMLead)
 if q: stmt=stmt.where(or_(CRMLead.name.ilike(f"%{q}%"),CRMLead.email.ilike(f"%{q}%"),CRMLead.phone.ilike(f"%{q}%")))
 if stage: stmt=stmt.where(CRMLead.stage==stage)
 total=db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
 return {"items":[lead_out(x,db) for x in db.scalars(stmt.order_by(CRMLead.created_at.desc()).offset(offset).limit(min(limit,100))).all()],"total":total}
@router.post("/leads")
def create_lead(payload:dict,user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 name=str(payload.get("name","")).strip()
 if not name: raise HTTPException(400,"Lead name is required")
 source=payload.get("source","website"); stage=payload.get("stage","New")
 if source not in SOURCES or stage not in STAGES: raise HTTPException(400,"Invalid lead source or stage")
 email=str(payload.get("email") or "").strip().lower() or None
 phone=str(payload.get("phone") or "").strip() or None
 assigned_to=payload.get("assigned_to") or user.id
 if assigned_to and not db.get(User,assigned_to): raise HTTPException(400,"Assigned staff account does not exist")
 x=CRMLead(name=name,email=email,phone=phone,source=source,stage=stage,assigned_to=assigned_to,notes=str(payload.get("notes") or "").strip() or None)
 if payload.get("next_followup_at"):
  try: x.next_followup_at=datetime.fromisoformat(str(payload["next_followup_at"]).replace("Z","+00:00"))
  except ValueError: raise HTTPException(400,"Invalid follow-up date; send an ISO date and time")
 db.add(x);db.flush();db.add(CRMActivity(lead_id=x.id,actor_id=user.id,activity_type="lead_created",title="Lead created",details={"source":source}));db.commit();db.refresh(x);return lead_out(x)
@router.patch("/leads/{lead_id}")
def update_lead(lead_id:str,payload:dict,user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 x=db.get(CRMLead,lead_id)
 if not x: raise HTTPException(404,"Lead not found")
 if "name" in payload:
  name=str(payload.get("name") or "").strip()
  if not name: raise HTTPException(400,"Lead name cannot be empty")
  x.name=name
 if "email" in payload: x.email=str(payload.get("email") or "").strip().lower() or None
 if "phone" in payload: x.phone=str(payload.get("phone") or "").strip() or None
 if "notes" in payload: x.notes=str(payload.get("notes") or "").strip() or None
 if "assigned_to" in payload:
  assigned_to=payload.get("assigned_to") or None
  if assigned_to and not db.get(User,assigned_to): raise HTTPException(400,"Assigned staff account does not exist")
  x.assigned_to=assigned_to
 if "stage" in payload:
  if payload["stage"] not in STAGES: raise HTTPException(400,"Invalid lead stage")
  x.stage=payload["stage"]
 if "next_followup_at" in payload:
  if payload["next_followup_at"]:
   try: x.next_followup_at=datetime.fromisoformat(str(payload["next_followup_at"]).replace("Z","+00:00"))
   except ValueError: raise HTTPException(400,"Invalid follow-up date; send an ISO date and time")
  else: x.next_followup_at=None
 db.add(CRMActivity(lead_id=x.id,actor_id=user.id,activity_type="lead_updated",title="Lead updated",details=payload));db.commit();db.refresh(x);return lead_out(x)
@router.get("/follow-ups/overdue")
def overdue(user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 now=datetime.now(timezone.utc); rows=db.scalars(select(CRMLead).where(CRMLead.next_followup_at<now,CRMLead.stage.not_in(["Converted","Lost","Not Interested"])).order_by(CRMLead.next_followup_at)).all();return {"items":[lead_out(x) for x in rows],"total":len(rows)}
@router.post("/activities")
def log_activity(payload:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 customer_id=payload.get("customer_id");lead_id=payload.get("lead_id")
 if not customer_id and not lead_id: raise HTTPException(400,"customer_id or lead_id is required")
 if customer_id and not db.get(User,customer_id): raise HTTPException(404,"Customer not found")
 if lead_id and not db.get(CRMLead,lead_id): raise HTTPException(404,"Lead not found")
 x=CRMActivity(customer_id=customer_id,lead_id=lead_id,actor_id=user.id,activity_type=payload.get("activity_type","note"),channel=payload.get("channel","system"),title=payload.get("title","Activity"),details=payload.get("details"));db.add(x);db.commit();return {"id":x.id}
@router.get("/customers/{customer_id}")
def customer360(customer_id:str,user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 customer=db.get(User,customer_id)
 if not customer: raise HTTPException(404,"Customer not found")
 activities=db.scalars(select(CRMActivity).where(CRMActivity.customer_id==customer_id).order_by(CRMActivity.occurred_at.desc()).limit(100)).all()
 orders=db.scalars(select(RetailOrder).where(RetailOrder.user_id==customer_id).order_by(RetailOrder.created_at.desc()).limit(30)).all()
 jobs=db.scalars(select(TryOnJob).where(TryOnJob.shopper_id==customer_id).order_by(TryOnJob.created_at.desc()).limit(30)).all()
 cart=db.scalar(select(func.count()).select_from(ShoppingCartItem).where(ShoppingCartItem.user_id==customer_id)) or 0
 wishlist=db.scalar(select(func.count()).select_from(WishlistItem).where(WishlistItem.user_id==customer_id)) or 0
 return {"customer":{"id":customer.id,"email":customer.email,"full_name":customer.full_name,"is_active":customer.is_active},"orders":[{"order_number":o.order_number,"status":o.status,"payment_status":o.payment_status,"total":str(o.total),"created_at":o.created_at} for o in orders],"tryon":[{"id":j.id,"status":j.status,"created_at":j.created_at} for j in jobs],"cart_items":cart,"wishlist_items":wishlist,"activities":[{"id":a.id,"type":a.activity_type,"channel":a.channel,"title":a.title,"details":a.details,"occurred_at":a.occurred_at} for a in activities]}
@router.get("/customers/{customer_id}/preferences")
def preferences(customer_id:str,user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 x=db.scalar(select(CustomerCommunicationPreference).where(CustomerCommunicationPreference.customer_id==customer_id));return {"customer_id":customer_id,**({k:getattr(x,k) for k in ("email_marketing","sms_marketing","whatsapp_marketing","transactional_email","transactional_sms","transactional_whatsapp")} if x else {"email_marketing":False,"sms_marketing":False,"whatsapp_marketing":False,"transactional_email":True,"transactional_sms":True,"transactional_whatsapp":False})}
@router.put("/customers/{customer_id}/preferences")
def set_preferences(customer_id:str,payload:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 if user.id!=customer_id and user.role.code not in ("admin","super_admin"): raise HTTPException(403,"Not authorised")
 x=db.scalar(select(CustomerCommunicationPreference).where(CustomerCommunicationPreference.customer_id==customer_id))
 if not x: x=CustomerCommunicationPreference(customer_id=customer_id);db.add(x)
 allowed=("email_marketing","sms_marketing","whatsapp_marketing","transactional_email","transactional_sms","transactional_whatsapp")
 for k in allowed:
  if k in payload: setattr(x,k,bool(payload[k]))
 if payload.get("opt_out_all"): x.email_marketing=x.sms_marketing=x.whatsapp_marketing=False;x.opted_out_at=datetime.now(timezone.utc)
 db.commit();return {"customer_id":customer_id,"updated":True}
@router.get("/templates")
def templates(user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 return {"items":[{"id":x.id,"code":x.code,"name":x.name,"channel":x.channel,"subject":x.subject,"body":x.body,"category":x.category,"is_active":x.is_active} for x in db.scalars(select(CommunicationTemplate).order_by(CommunicationTemplate.name)).all()]}
@router.post("/templates")
def create_template(payload:dict,user:User=Depends(crm_staff),db:Session=Depends(get_db)):
    channel=str(payload.get("channel") or "").strip().lower()
    code=str(payload.get("code") or "").strip()
    name=str(payload.get("name") or "").strip()
    body=str(payload.get("body") or "").strip()
    category=str(payload.get("category") or "transactional").strip().lower()
    subject=str(payload.get("subject") or "").strip() or None
    if channel not in ("email","sms","whatsapp"):
        raise HTTPException(400,"Choose email, SMS or WhatsApp")
    if not code or not name or not body:
        raise HTTPException(400,"Template code, name and message body are required")
    if len(code)>80 or len(name)>160 or (subject and len(subject)>240):
        raise HTTPException(400,"Template code, name or subject is too long")
    if db.scalar(select(CommunicationTemplate).where(CommunicationTemplate.code==code)):
        raise HTTPException(409,"A template with this code already exists")
    x=CommunicationTemplate(code=code,name=name,channel=channel,subject=subject,body=body,category=category)
    db.add(x);db.commit();db.refresh(x)
    return {"id":x.id,"code":x.code,"name":x.name,"channel":x.channel,"category":x.category}

@router.get("/automations")
def list_automations(user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 rows=db.scalars(select(AutomationRule).order_by(AutomationRule.created_at.desc())).all()
 return {"items":[{"id":x.id,"name":x.name,"trigger_event":x.trigger_event,"channel":x.channel,"template_id":x.template_id,"delay_minutes":x.delay_minutes,"max_attempts":x.max_attempts,"working_hours_only":x.working_hours_only,"requires_approval":x.requires_approval,"is_active":x.is_active,"stop_condition":x.stop_condition,"created_at":x.created_at} for x in rows]}

@router.post("/automations")
def create_automation(payload:dict,user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 t=db.get(CommunicationTemplate,payload.get("template_id"))
 if not t: raise HTTPException(404,"Template not found")
 name=str(payload.get("name") or "").strip()
 trigger=str(payload.get("trigger_event") or "").strip()
 if not name or not trigger: raise HTTPException(400,"Automation name and trigger event are required")
 try:
  delay=int(payload.get("delay_minutes",0)); attempts=int(payload.get("max_attempts",1))
 except (TypeError,ValueError):
  raise HTTPException(400,"Delay and retry count must be whole numbers")
 if delay<0 or delay>525600 or attempts<1 or attempts>10:
  raise HTTPException(400,"Delay must be 0–525600 minutes and retries 1–10")
 x=AutomationRule(name=name,trigger_event=trigger,channel=t.channel,template_id=t.id,delay_minutes=delay,max_attempts=attempts,working_hours_only=bool(payload.get("working_hours_only",True)),requires_approval=True,is_active=False,stop_condition=str(payload.get("stop_condition") or "").strip() or None)
 db.add(x);db.commit();db.refresh(x);return {"id":x.id,"status":"draft_requires_approval"}
@router.get("/communications")
def communications(limit:int=20,offset:int=0,user:User=Depends(crm_staff),db:Session=Depends(get_db)):
 limit=min(100,max(1,limit));offset=max(0,offset)
 stmt=select(CommunicationLog);total=db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
 rows=db.scalars(stmt.order_by(CommunicationLog.created_at.desc()).offset(offset).limit(limit)).all();return {"items":[{"id":x.id,"customer_id":x.customer_id,"channel":x.channel,"recipient":x.recipient,"subject":x.subject,"status":x.status,"error":x.error_message,"created_at":x.created_at,"sent_at":x.sent_at} for x in rows],"total":total,"limit":limit,"offset":offset}
