from datetime import datetime, timezone
import uuid
from sqlalchemy import String, DateTime, Boolean, ForeignKey, Text, JSON, Integer
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base
def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)
class CRMLead(Base):
 __tablename__="crm_leads"
 id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
 customer_id: Mapped[str|None]=mapped_column(ForeignKey("users.id"),index=True)
 name: Mapped[str]=mapped_column(String(180)); email: Mapped[str|None]=mapped_column(String(254),index=True); phone: Mapped[str|None]=mapped_column(String(30),index=True)
 source: Mapped[str]=mapped_column(String(40),default="website"); stage: Mapped[str]=mapped_column(String(30),default="New",index=True)
 assigned_to: Mapped[str|None]=mapped_column(ForeignKey("users.id"),index=True); notes: Mapped[str|None]=mapped_column(Text)
 next_followup_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True),index=True)
 created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now); updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)
class CRMActivity(Base):
 __tablename__="crm_activities"
 id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid); customer_id: Mapped[str|None]=mapped_column(ForeignKey("users.id"),index=True); lead_id: Mapped[str|None]=mapped_column(ForeignKey("crm_leads.id"),index=True); actor_id: Mapped[str|None]=mapped_column(ForeignKey("users.id"))
 activity_type: Mapped[str]=mapped_column(String(50),index=True); channel: Mapped[str]=mapped_column(String(30),default="system"); title: Mapped[str]=mapped_column(String(220)); details: Mapped[dict|None]=mapped_column(JSON); occurred_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,index=True)
class CustomerCommunicationPreference(Base):
 __tablename__="customer_communication_preferences"
 id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid); customer_id: Mapped[str]=mapped_column(ForeignKey("users.id"),unique=True,index=True)
 email_marketing: Mapped[bool]=mapped_column(Boolean,default=False); sms_marketing: Mapped[bool]=mapped_column(Boolean,default=False); whatsapp_marketing: Mapped[bool]=mapped_column(Boolean,default=False)
 transactional_email: Mapped[bool]=mapped_column(Boolean,default=True); transactional_sms: Mapped[bool]=mapped_column(Boolean,default=True); transactional_whatsapp: Mapped[bool]=mapped_column(Boolean,default=False)
 opted_out_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True)); updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)
class CommunicationTemplate(Base):
 __tablename__="communication_templates"
 id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid); code: Mapped[str]=mapped_column(String(80),unique=True,index=True); name: Mapped[str]=mapped_column(String(160)); channel: Mapped[str]=mapped_column(String(20)); subject: Mapped[str|None]=mapped_column(String(240)); body: Mapped[str]=mapped_column(Text); category: Mapped[str]=mapped_column(String(30),default="transactional"); is_active: Mapped[bool]=mapped_column(Boolean,default=True); updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)
class CommunicationLog(Base):
 __tablename__="communication_logs"
 id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid); customer_id: Mapped[str|None]=mapped_column(ForeignKey("users.id"),index=True); lead_id: Mapped[str|None]=mapped_column(ForeignKey("crm_leads.id"),index=True); template_id: Mapped[str|None]=mapped_column(ForeignKey("communication_templates.id"))
 channel: Mapped[str]=mapped_column(String(20)); recipient: Mapped[str]=mapped_column(String(254)); subject: Mapped[str|None]=mapped_column(String(240)); body: Mapped[str]=mapped_column(Text); status: Mapped[str]=mapped_column(String(20),default="queued",index=True); provider_message_id: Mapped[str|None]=mapped_column(String(160)); error_message: Mapped[str|None]=mapped_column(Text); sent_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True)); created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
class AutomationRule(Base):
 __tablename__="automation_rules"
 id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid); name: Mapped[str]=mapped_column(String(160)); trigger_event: Mapped[str]=mapped_column(String(60),index=True); channel: Mapped[str]=mapped_column(String(20)); template_id: Mapped[str]=mapped_column(ForeignKey("communication_templates.id")); delay_minutes: Mapped[int]=mapped_column(Integer,default=0); max_attempts: Mapped[int]=mapped_column(Integer,default=1); working_hours_only: Mapped[bool]=mapped_column(Boolean,default=True); requires_approval: Mapped[bool]=mapped_column(Boolean,default=True); is_active: Mapped[bool]=mapped_column(Boolean,default=False); stop_condition: Mapped[str|None]=mapped_column(String(120)); created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
