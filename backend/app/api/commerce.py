from datetime import datetime, timezone, timedelta, date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from uuid import uuid4
from types import SimpleNamespace
import secrets
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from xml.sax.saxutils import escape
import hashlib, hmac, json, re, requests, logging
from fastapi import APIRouter, Depends, HTTPException, Header, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select, func, or_, and_, exists
from sqlalchemy.orm import Session, aliased
from app.core.config import settings
from app.core.database import get_db
from app.api.deps import current_user, optional_current_user, allow_roles, has_permission
from app.services.payment_accounts import menmozhi_credentials
from app.services.privacy import validate_registration_photo_consents
from app.services.order_notifications import notify_new_order
from app.services.webhook_events import event_identity, begin_webhook, finish_webhook
from app.services.tryon_billing import verify_captured_payment, apply_captured_image_credits
from app.services.marketplace_ledger import record_marketplace_sale_ledger, adjust_marketplace_ledger_for_refund
from app.services.realtime import redis_event_stream
from app.services.tenancy import tenant_for_user, tenant_setting, resolve_public_tenant
from app.services.tenancy import tenant_for_user, tenant_setting
from app.models import OrderNotification, WebhookEvent, TryOnCreditPurchase, AICreditWallet, AICreditTransaction, MarketplaceSellerProfile
from app.models import (User, Role, Tenant, TenantSetting, Product, ProductVariant, Inventory, CustomerAddress, ShoppingCartItem, WishlistItem,
 RetailOrder, RetailOrderItem, OrderInventoryReservation, RetailPayment, RetailRefund, RetailInvoice, BusinessSetting, Branch, ProductImage, UserPrivacyConsent, CommerceActivityEvent, RetailOrderStatusEvent, CustomerIssue, CustomerIssueMessage, UserBranchAccess)

router=APIRouter(prefix='/commerce',tags=['e-commerce'])
logger=logging.getLogger(__name__)

def commerce_settings_access(user:User=Depends(current_user),db:Session=Depends(get_db)):
 if user.role.code in ('admin','super_admin') or has_permission(db,user,'storefront.manage'):
  return user
 raise HTTPException(403,'Missing permission: storefront.manage')

def shopper_user(user:User=Depends(current_user)):
 # Retailer accounts may also act as buyers in the cross-tenant marketplace.
 # Order and cart records remain scoped to the authenticated user and selected seller.
 allowed_roles = ('customer', 'admin', 'end_user', 'staff', 'manager', 'super_admin')
 if user.role.code not in allowed_roles:
  raise HTTPException(403,'A customer or retailer account is required')
 return user

def resolve_checkout_retailer_id(db,user,product_retailer_ids):
 seller_ids={value for value in product_retailer_ids if value}
 if len(seller_ids)>1:
  raise HTTPException(409,'Your cart contains products from multiple retailers. Checkout one retailer at a time.')
 # Products uploaded by Super Admin are shared catalogue items and have no
 # retailer_id. Use the customer's tenant link for retailer-scoped payments.
 if seller_ids:
  return next(iter(seller_ids))
 tenant_id=getattr(user,'retailer_id',None) or getattr(user,'parent_user_id',None)
 if tenant_id:
  return tenant_id
 # Older customer accounts may predate tenant linking. Fall back only to the
 # explicitly configured bootstrap retailer, never to an arbitrary tenant.
 retailer_owner=db.scalar(
  select(User).join(Role,Role.id==User.role_id)
  .where(User.email==settings.ADMIN_EMAIL.strip().lower(),Role.code=='admin')
 )
 return (retailer_owner.retailer_id or retailer_owner.id) if retailer_owner else None
def cart_variant_tenant_scope(tenant_id):
 # Match storefront visibility: legacy variants may have no tenant_id.
 # Product ownership is checked independently before this predicate is used.
 return or_(ProductVariant.tenant_id==tenant_id,ProductVariant.tenant_id.is_(None))

CENT=Decimal('0.01')
def money(v): return Decimal(str(v)).quantize(CENT,rounding=ROUND_HALF_UP)
def address_dict(a): return {k:getattr(a,k) for k in ['id','label','recipient_name','phone','line1','line2','city','state','pincode','country','is_default']}
def order_dict(o,db,seller_view=False):
 items=db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id==o.id)).all()
 reservation_rows=db.execute(
  select(OrderInventoryReservation,Inventory,Branch)
  .join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .outerjoin(Branch,Branch.id==Inventory.branch_id)
  .where(OrderInventoryReservation.order_id==o.id)
 ).all()
 fulfilment=[
  {'product_id':inventory.product_id,'variant_id':inventory.variant_id,'branch_id':inventory.branch_id,
   'branch_name':branch.name if branch else 'Unassigned stock','quantity':reservation.quantity,'reservation_status':reservation.status}
  for reservation,inventory,branch in reservation_rows
 ]
 fulfilment_branches=sorted({row['branch_name'] for row in fulfilment})
 refund_rows=db.execute(
  select(RetailRefund,User).outerjoin(User,User.id==RetailRefund.actor_user_id)
  .join(RetailPayment,RetailPayment.id==RetailRefund.payment_id)
  .where(RetailPayment.order_id==o.id)
  .order_by(RetailRefund.created_at.asc())
 ).all()
 refunds=[{
  'id':refund.id,'amount':str(refund.amount),'status':refund.status,'reason':refund.reason,
  'method':refund.refund_method,'reference':refund.reference,'gateway_refund_id':refund.gateway_refund_id,
  'actor_name':actor.full_name if actor else 'System','actor_email':actor.email if actor else None,
  'created_at':refund.created_at,'processed_at':refund.processed_at
 } for refund,actor in refund_rows]
 processed_refund_total=sum((money(row['amount']) for row in refunds if row['status']=='processed'),Decimal('0.00'))
 tenant=db.get(Tenant,o.tenant_id) if getattr(o,'tenant_id',None) else None
 buyer=db.get(User,o.user_id) if getattr(o,'user_id',None) else None
 return {
  'id':o.id,'order_number':o.order_number,'tenant_id':getattr(o,'tenant_id',None),
  'store':{'id':tenant.id,'slug':tenant.slug,'name':tenant.display_name} if tenant else None,
  'customer':({'name':'Customer'} if seller_view else ({'name':buyer.full_name,'email':buyer.email,'phone':buyer.phone} if buyer else {'name':o.guest_name or (o.address_snapshot or {}).get('recipient_name'),'email':o.guest_email,'phone':o.guest_phone or (o.address_snapshot or {}).get('phone')})),
  'status':o.status,'payment_status':o.payment_status,
  'payment_method':o.payment_method,'notes':o.notes,
  'buyer_gst_requested':bool(o.buyer_gst_requested),'buyer_gstin':o.buyer_gstin,'buyer_gst_name':o.buyer_gst_name,
  'refunds':refunds,'refund_total':str(processed_refund_total),
  'branch_id':o.branch_id,'fulfilment_branches':fulfilment_branches,'fulfilment_allocations':fulfilment,
  'subtotal':str(o.subtotal),'discount':str(o.discount),'tax_amount':str(o.tax_amount),
  'shipping_amount':str(o.shipping_amount),'total':str(o.total),'currency':o.currency,
  'address':({'delivery_details_withheld':True} if seller_view else o.address_snapshot),
  'items':[{'product_id':i.product_id,'variant_id':i.variant_id,'sku':i.sku,'name':i.product_name,
   'quantity':i.quantity,'unit_price':str(i.unit_price),'tax_amount':str(i.tax_amount),'line_total':str(i.line_total)} for i in items],
  'created_at':o.created_at
}
def record_commerce_activity(db,user,event_type,product,variant=None,quantity=1,extra_data=None):
 variant_name=(getattr(variant,'name',None) or '') if variant else None
 unit_price=getattr(variant,'selling_price',None) if variant else getattr(product,'selling_price',None)
 db.add(CommerceActivityEvent(
  user_id=user.id,event_type=event_type,product_id=product.id if product else None,
  variant_id=variant.id if variant else None,product_name=str(getattr(product,'name','Product') or 'Product')[:220],
  sku=(getattr(variant,'sku',None) or getattr(product,'sku',None)) if product else None,
  variant_name=variant_name,quantity=max(1,int(quantity or 1)),
  unit_price=money(unit_price) if unit_price is not None else None,
  currency=getattr(product,'currency','INR') or 'INR',extra_data=extra_data,
 ))

def has_variant_inventory(db,product_id,variant_id,branch_scope=None):
 filters=[Inventory.product_id==product_id,Inventory.variant_id==variant_id]
 if branch_scope is not None:
  filters.append(branch_scope)
 tracked=exists(select(Inventory.id).where(*filters))
 return bool(db.scalar(select(tracked)))

def cod_is_available(commerce_settings,product):
 settings_data=commerce_settings if isinstance(commerce_settings,dict) else {}
 retailer_enabled=bool(settings_data.get('cod_enabled',settings.COD_ENABLED))
 return retailer_enabled and bool(getattr(product,'cod_enabled',False))


def product_inventory_branch_scope(db, product):
 """Resolve active stock branches for current and legacy retailer products."""
 tenant_id=effective_product_tenant_id(db,product)
 owner_id=getattr(product,'retailer_id',None) or getattr(product,'created_by',None)
 tenant_branch=Branch.tenant_id==tenant_id if tenant_id else Branch.tenant_id.is_(None)
 legacy_branch=and_(Branch.tenant_id.is_(None),Branch.retailer_id==owner_id) if owner_id else False
 return or_(Inventory.branch_id.is_(None),Inventory.branch_id.in_(
  select(Branch.id).where(Branch.is_active.is_(True),or_(tenant_branch,legacy_branch))
 ))


def allocate_inventory_across_branches(db,product_id,variant_id,quantity,preferred_branch_id=None):
 """Allocate variant stock when variant tracking exists; otherwise use shared base stock."""
 effective_variant_id=variant_id
 if variant_id and not has_variant_inventory(db,product_id,variant_id,product_inventory_branch_scope(db,db.get(Product,product_id))):
  effective_variant_id=None
 product=db.get(Product,product_id)
 tenant_id=effective_product_tenant_id(db,product) if product else None
 owner_id=(getattr(product,'retailer_id',None) or getattr(product,'created_by',None)) if product else None
 query=select(Inventory).where(
  Inventory.product_id==product_id,
  Inventory.variant_id==effective_variant_id,
  Inventory.quantity>Inventory.reserved_quantity,
 )
 valid_branch_ids=select(Branch.id).where(
  Branch.is_active.is_(True),
  or_(
   Branch.tenant_id==tenant_id if tenant_id else Branch.tenant_id.is_(None),
   and_(Branch.tenant_id.is_(None),Branch.retailer_id==owner_id) if owner_id else False,
  )
 )
 if preferred_branch_id:
  # Allow retailer-wide/unassigned stock as well as the selected branch.
  query=query.where(or_(Inventory.branch_id.is_(None),Inventory.branch_id==preferred_branch_id))
 else:
  query=query.where(or_(Inventory.branch_id.is_(None),Inventory.branch_id.in_(valid_branch_ids)))
 # Lock inventory rows only; untracked variants share the same base-stock row.
 rows=db.scalars(query.order_by(Inventory.branch_id.asc(),Inventory.updated_at.desc()).with_for_update()).all()
 remaining=int(quantity)
 allocations=[]
 for inventory in rows:
  available=max(0,int(inventory.quantity or 0)-int(inventory.reserved_quantity or 0))
  if not available:
   continue
  take=min(remaining,available)
  if take:
   allocations.append((inventory,take))
   remaining-=take
  if remaining==0:
   break
 if remaining:
  raise HTTPException(409,'Insufficient stock across available branches for this product option; reduce the quantity or remove the item')
 return allocations


def record_order_activity(db,order,event_type,extra_data=None):
 items=db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id==order.id)).all()
 products=[{'name':i.product_name,'sku':i.sku,'quantity':int(i.quantity or 1),'variant_id':i.variant_id} for i in items]
 total_units=sum(int(i.quantity or 0) for i in items)
 payload={
  'order_id':order.id,'order_number':order.order_number,
  'payment_method':order.payment_method,'payment_status':order.payment_status,
  'order_status':order.status,'order_total':str(money(order.total)),
  'products':products,
  'contact_name':(order.address_snapshot or {}).get('recipient_name'),
  'contact_phone':(order.address_snapshot or {}).get('phone'),
  'buyer_gst_requested':bool(getattr(order,'buyer_gst_requested',False)),
  'buyer_gstin':getattr(order,'buyer_gstin',None),
  'buyer_gst_name':getattr(order,'buyer_gst_name',None),
 }
 if extra_data: payload.update(extra_data)
 db.add(CommerceActivityEvent(
  user_id=order.user_id,tenant_id=getattr(order,'tenant_id',None),event_type=event_type,product_name=f"Order {order.order_number}",
  quantity=max(1,total_units),unit_price=money(order.total),currency=order.currency or 'INR',
  extra_data=payload,
 ))


def append_order_status(db,order,actor,new_status,note='',previous_status=None):
 db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=actor.id if actor else None,
  previous_status=previous_status if previous_status is not None else order.status,new_status=new_status,note=(note or '')[:1000]))


GST_STATE_CODES = {"JAMMU AND KASHMIR":"01","HIMACHAL PRADESH":"02","PUNJAB":"03","CHANDIGARH":"04","UTTARAKHAND":"05","HARYANA":"06","DELHI":"07","RAJASTHAN":"08","UTTAR PRADESH":"09","BIHAR":"10","SIKKIM":"11","ARUNACHAL PRADESH":"12","NAGALAND":"13","MANIPUR":"14","MIZORAM":"15","TRIPURA":"16","MEGHALAYA":"17","ASSAM":"18","WEST BENGAL":"19","JHARKHAND":"20","ODISHA":"21","CHHATTISGARH":"22","MADHYA PRADESH":"23","GUJARAT":"24","MAHARASHTRA":"27","KARNATAKA":"29","GOA":"30","KERALA":"32","TAMIL NADU":"33","PUDUCHERRY":"34","TELANGANA":"36","ANDHRA PRADESH":"37","LADAKH":"38"}

def gst_tax_breakdown(db, order, supplier):
    profile = db.scalar(select(MarketplaceSellerProfile).where(MarketplaceSellerProfile.tenant_id == order.tenant_id)) if order.tenant_id else None
    gstin = (profile.gstin if profile.gst_registered else None) if profile else supplier.get("gstin")
    state = (profile.state if profile else None) or supplier.get("state")
    seller_code = str(gstin)[:2] if gstin else GST_STATE_CODES.get(str(state or "").strip().upper())
    address = order.address_snapshot or {}
    buyer_code = str(order.buyer_gstin)[:2] if order.buyer_gst_requested and order.buyer_gstin else GST_STATE_CODES.get(str(address.get("state") or "").strip().upper())
    tax = Decimal(str(order.tax_amount or 0)).quantize(CENT)
    out = {"tax_amount": str(tax), "tax_mode": "undetermined", "cgst": "0.00", "sgst": "0.00", "igst": "0.00", "seller_state_code": seller_code, "place_of_supply_state_code": buyer_code}
    if tax <= 0: out["tax_mode"] = "no_gst_collected"
    elif seller_code and buyer_code and seller_code == buyer_code:
        half = (tax / Decimal("2")).quantize(CENT, rounding=ROUND_HALF_UP)
        out.update({"tax_mode": "intra_state", "cgst": str(half), "sgst": str(tax-half)})
    elif seller_code and buyer_code: out.update({"tax_mode": "inter_state", "igst": str(tax)})
    return out


def ensure_invoice(db, order):
 invoice=db.scalar(select(RetailInvoice).where(RetailInvoice.order_id==order.id))
 if invoice: return invoice
 from reportlab.lib import colors
 from reportlab.lib.pagesizes import A4
 from reportlab.lib.styles import getSampleStyleSheet
 from reportlab.lib.units import mm
 from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
 from xml.sax.saxutils import escape
 supplier=tenant_setting(db,order.tenant_id or order.retailer_id,"business_profile",{})
 if order.tenant_id:
  seller_profile=db.scalar(select(MarketplaceSellerProfile).where(MarketplaceSellerProfile.tenant_id==order.tenant_id))
  if seller_profile:
   supplier={**(supplier or {}),"legal_name":seller_profile.legal_name or (supplier or {}).get("legal_name"),
    "gstin":seller_profile.gstin if seller_profile.gst_registered else None,
    "state":seller_profile.state or (supplier or {}).get("state")}
 if not supplier and order.tenant_id is None and order.retailer_id is None:
  settings_row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='business_profile')) or db.scalar(select(BusinessSetting).where(BusinessSetting.key=='profile'))
  supplier=settings_row.value if settings_row else {}
 now=datetime.now(timezone.utc)
 number='INV-'+order.order_number
 out=Path('/app/uploads/invoices'); out.mkdir(parents=True,exist_ok=True); path=out/(order.id+'.pdf')
 styles=getSampleStyleSheet(); story=[]
 supplier=supplier or {}
 tax_breakdown=gst_tax_breakdown(db,order,supplier)
 supplier={**supplier,'tax_breakdown':tax_breakdown}
 story.append(Paragraph(escape(str(supplier.get('display_name') or supplier.get('legal_name') or 'Retail Business')),styles['Title']))
 story.append(Paragraph('<br/>'.join(escape(str(supplier.get(k,''))) for k in ['legal_name','address','phone','email','gstin'] if supplier.get(k)),styles['Normal']))
 story.append(Spacer(1,8*mm)); story.append(Paragraph('TAX INVOICE',styles['Heading1']))
 story.append(Paragraph(f'Invoice: {number}<br/>Order: {order.order_number}<br/>Date: {now.strftime("%d-%m-%Y %H:%M UTC")}',styles['Normal']))
 a=order.address_snapshot or {}; story.append(Spacer(1,4*mm)); story.append(Paragraph('Bill to / Ship to',styles['Heading2']))
 buyer_lines=[str(a.get(k,'')) for k in ['recipient_name','phone','line1','line2','city','state','pincode','country'] if a.get(k)]
 if getattr(order,'buyer_gst_requested',False) and getattr(order,'buyer_gstin',None):
  buyer_lines.extend([f'GSTIN: {order.buyer_gstin}',f'GST billing name: {getattr(order,"buyer_gst_name",None) or a.get("recipient_name","")}'])
 story.append(Paragraph('<br/>'.join(escape(value) for value in buyer_lines),styles['Normal']))
 items=db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id==order.id)).all()
 rows=[['Item / SKU','Qty','Unit price','Tax','Line total']]
 for item in items: rows.append([f'{item.product_name} / {item.sku}',str(item.quantity),f'INR {money(item.unit_price):,.2f}',f'INR {money(item.tax_amount):,.2f}',f'INR {money(item.line_total):,.2f}'])
 table=Table(rows,colWidths=[75*mm,15*mm,30*mm,25*mm,30*mm],repeatRows=1)
 table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#2456a6')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('GRID',(0,0),(-1,-1),.4,colors.HexColor('#cbd5e1')),('ALIGN',(1,1),(-1,-1),'RIGHT'),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('FONTSIZE',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),6)]))
 story.extend([Spacer(1,6*mm),table,Spacer(1,5*mm)])
 totals=[['Subtotal',f'INR {money(order.subtotal):,.2f}'],['Discount',f'INR {money(order.discount):,.2f}']]
 if tax_breakdown["tax_mode"]=="intra_state":
  totals.extend([['CGST',f'INR {Decimal(tax_breakdown["cgst"]):,.2f}'],['SGST',f'INR {Decimal(tax_breakdown["sgst"]):,.2f}']])
 elif tax_breakdown["tax_mode"]=="inter_state":
  totals.append(['IGST',f'INR {Decimal(tax_breakdown["igst"]):,.2f}'])
 elif money(order.tax_amount)>0:
  totals.append(['GST (place of supply needs verification)',f'INR {money(order.tax_amount):,.2f}'])
 totals.extend([['Shipping',f'INR {money(order.shipping_amount):,.2f}'],['Total',f'INR {money(order.total):,.2f}']])
 total_table=Table(totals,colWidths=[120*mm,55*mm],hAlign='RIGHT'); total_table.setStyle(TableStyle([('ALIGN',(1,0),(1,-1),'RIGHT'),('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold'),('LINEABOVE',(0,-1),(-1,-1),1,colors.HexColor('#2456a6'))]))
 story.extend([total_table,Spacer(1,8*mm),Paragraph('This invoice reflects the order and tax information configured by the retailer. Confirm statutory GST particulars and tax treatment with your GST practitioner.',styles['Italic'])])
 SimpleDocTemplate(str(path),pagesize=A4,rightMargin=15*mm,leftMargin=15*mm,topMargin=15*mm,bottomMargin=15*mm).build(story)
 invoice=RetailInvoice(order_id=order.id,invoice_number=number,file_path=str(path),supplier_snapshot=supplier); db.add(invoice); return invoice

def effective_product_tenant_id(db, product):
 # Older marketplace rows may still have retailer_id populated while tenant_id
 # was left NULL by an earlier import. Resolve only through the retailer owner
 # relationship; never infer ownership from the shopper's requested tenant.
 if not product:
  return None
 if product.tenant_id:
  return product.tenant_id
 if db is not None:
  owner_ids={value for value in (product.retailer_id, product.created_by) if value}
  if owner_ids:
   owner_tenants=set(db.scalars(select(Tenant.id).where(Tenant.owner_user_id.in_(owner_ids))).all())
   if len(owner_tenants)==1:
    return next(iter(owner_tenants))
 return None


def cart_items_for_tenant(cart_rows,products_by_id,tenant_id,db=None):
 selected=[]
 for row in cart_rows:
  product=products_by_id.get(row.product_id)
  product_tenant_id=effective_product_tenant_id(db,product) if db is not None else getattr(product,'tenant_id',None)
  if not product or product_tenant_id!=tenant_id:
   continue
  if row.tenant_id not in (None,tenant_id):
   raise HTTPException(409,'Cart ownership does not match the selected retailer store.')
  row.tenant_id=tenant_id
  selected.append(row)
 if not selected:
  raise HTTPException(400,'Your cart is empty for this retailer store.')
 return selected


def get_cart(db,user_id,tenant_id=None):
 rows=db.scalars(select(ShoppingCartItem).where(ShoppingCartItem.user_id==user_id)).all()
 out=[]
 for row in rows:
  p=db.get(Product,row.product_id)
  v=db.get(ProductVariant,row.variant_id) if row.variant_id else None
  if not p or not p.is_published or p.status!='approved' or p.is_archived:
   continue
  if row.tenant_id is None and effective_product_tenant_id(db,p):
   row.tenant_id=effective_product_tenant_id(db,p)
  if tenant_id and row.tenant_id != tenant_id:
   continue
  if row.variant_id and (not v or not v.is_active):
   continue
  price=money(v.selling_price if v and v.selling_price is not None else (p.discount_price or p.selling_price))
  variant_stock_managed=bool(row.variant_id) and has_variant_inventory(db,p.id,row.variant_id,product_inventory_branch_scope(db,p))
  stock_variant_id=row.variant_id if variant_stock_managed else None
  stockq=select(func.coalesce(func.sum(Inventory.quantity-Inventory.reserved_quantity),0)).where(
   Inventory.product_id==p.id,
   Inventory.variant_id==stock_variant_id,
   product_inventory_branch_scope(db,p)
  )
  stock=max(0,int(db.scalar(stockq) or 0))
  image=(v.image_url if v and v.image_url else db.scalar(select(ProductImage.image_url).where(ProductImage.product_id==p.id).order_by(ProductImage.is_primary.desc(),ProductImage.sort_order).limit(1)))
  out.append({
   'id':row.id,'product_id':p.id,'variant_id':row.variant_id,
   'sku':v.sku if v else p.sku,'name':p.name,
   'variant_name':v.name if v else None,
   'variant_attributes':(v.attributes or {}) if v else {},
   'price':str(price),'quantity':row.quantity,'stock':stock,
   'stock_pool_key':f"{p.id}:{stock_variant_id or 'base'}",
   'stock_pool_shared':bool(row.variant_id and not variant_stock_managed),
   'tax_rate':str(p.tax_rate),'delivery_fee':str(money((p.attributes or {}).get('delivery_fee',0))),'cod_enabled':bool(p.cod_enabled),'image':image
  })
 return out

@router.get('/config')
def commerce_config(tenant_slug:str|None=None,db:Session=Depends(get_db)):
 tenant=resolve_public_tenant(db,tenant_slug) if tenant_slug else None
 cfg=tenant_setting(db,tenant.id,'commerce_settings',{}) if tenant else {}
 profile_data=tenant_setting(db,tenant.id,'business_profile',{}) if tenant else {}
 brand_data=tenant_setting(db,tenant.id,'business_branding',{}) if tenant else {}
 try:
  shipping_fee=money(cfg.get('shipping_fee',settings.DEFAULT_SHIPPING_FEE))
 except Exception:
  shipping_fee=money(settings.DEFAULT_SHIPPING_FEE)
 configured_mode=(settings.PAYMENT_MODE or 'simulation').strip().lower()
 if configured_mode in ('live','razorpay_live'):
  payment_mode='razorpay_live'
 elif configured_mode in ('test','razorpay_test'):
  payment_mode='razorpay_test'
 elif configured_mode=='simulation' and settings.APP_ENV.lower()=='production':
  payment_mode='unavailable'
 else:
  payment_mode='simulation'
 return {'tenant':{'id':tenant.id,'slug':tenant.slug,'name':tenant.display_name} if tenant else None,'cod_enabled':bool(cfg.get('cod_enabled',settings.COD_ENABLED)),'shipping_fee':str(shipping_fee),'currency':profile_data.get('currency','INR'),'payment_mode':payment_mode,'simulation_enabled':payment_mode=='simulation','business':profile_data,'branding':brand_data}

def validate_customer_registration_fields(data):
 from app.core.security import validate_customer_password
 email=str(data.get('email') or '').strip().lower()
 full_name=str(data.get('full_name') or '').strip()
 phone=str(data.get('phone') or '').strip()
 password=str(data.get('password') or '')
 confirm_password=str(data.get('confirm_password') or '')
 if not full_name or not email or not phone or not password or not confirm_password:
  raise HTTPException(400,'Please complete your name, email, phone, password and confirm password fields.')
 if len(full_name)<3:
  raise HTTPException(400,'Name must contain at least 3 characters.')
 if len(full_name)>160:
  raise HTTPException(400,'Name must be 160 characters or fewer.')
 if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email):
  raise HTTPException(400,'Enter a valid email address.')
 if not re.fullmatch(r'[0-9+().\-\s]+',phone) or not 7<=len(re.sub(r'\D','',phone))<=15:
  raise HTTPException(400,'Enter a valid phone number containing 7 to 15 digits.')
 if not validate_customer_password(password):
  raise HTTPException(400,'Password must be 8–15 characters and include at least one uppercase letter, one lowercase letter, one number and one special character.')
 if password!=confirm_password:
  raise HTTPException(400,'Password and confirm password do not match.')
 return email,full_name,phone,password


@router.post('/register')
def customer_register(data:dict,request:Request,db:Session=Depends(get_db)):
 from app.core.security import hash_password
 from datetime import timedelta
 email,full_name,phone,password=validate_customer_registration_fields(data)
 from app.api.routes import check_captcha
 check_captcha(db,data.get('captcha_id'),data.get('captcha_answer'))
 if db.scalar(select(User).where(User.email==email)): raise HTTPException(409,'An account with this email already exists')
 try:
  ai_ok,storage_ok=validate_registration_photo_consents(
   data.get('ai_photo_processing_consent'),
   data.get('photo_server_storage_consent'),
  )
 except ValueError as error:
  raise HTTPException(400,str(error))
 role=db.scalar(select(Role).where(Role.code=='customer'))
 if not role: raise HTTPException(500,'Customer role is not configured')
 tenant_slug=str(data.get('tenant_slug') or '').strip() or None
 tenant=resolve_public_tenant(db,tenant_slug)
 user=User(
  email=email,full_name=full_name,password_hash=hash_password(password),
  role_id=role.id,phone=phone,is_active=True,is_verified=False,
  parent_user_id=tenant.owner_user_id,
  retailer_id=tenant.owner_user_id,
  tenant_id=tenant.id,
 )
 db.add(user); db.flush()
 consent=UserPrivacyConsent(
  user_id=user.id,
  ai_photo_processing=ai_ok,
  photo_server_storage=storage_ok,
  policy_version='2026-12-06-v1',
  consented_at=datetime.now(timezone.utc),
  withdrawn_at=None,
  source='registration',
  ip_address=(request.client.host if request.client else None),
  user_agent=request.headers.get('user-agent','')[:1000],
 )
 db.add(consent); db.commit()
 from app.api.routes import issue_otp
 try:
  challenge=issue_otp(db,email,'verify_email',request)
 except HTTPException as error:
  if error.status_code!=503:
   raise
  # The account is already safely created. Keep the customer on the OTP screen
  # so they can retry delivery with Resend OTP after the mail service is fixed.
  db.rollback()
  challenge={
   'ok':False,
   'delivery_status':'failed',
   'message':'Your account was created, but the verification email could not be sent. Please use Resend OTP to try again.',
   'resend_after_seconds':0,
  }
  return {'created':True,'message':challenge['message'],'verification':challenge}
 return {'created':True,'message':'Account created. Verify your email using the code sent to you.','verification':challenge}

@router.get('/addresses')
def list_addresses(user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 return [address_dict(x) for x in db.scalars(select(CustomerAddress).where(CustomerAddress.user_id==user.id).order_by(CustomerAddress.is_default.desc(),CustomerAddress.created_at.desc())).all()]

@router.post('/addresses')
def create_address(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 required=['recipient_name','phone','line1','city','state','pincode']
 if any(not str(data.get(k,'')).strip() for k in required): raise HTTPException(400,'Complete all required address fields')
 if data.get('is_default'): db.query(CustomerAddress).filter(CustomerAddress.user_id==user.id).update({'is_default':False})
 a=CustomerAddress(user_id=user.id,label=data.get('label','Home'),recipient_name=data['recipient_name'],phone=data['phone'],line1=data['line1'],line2=data.get('line2'),city=data['city'],state=data['state'],pincode=data['pincode'],country=data.get('country','India'),is_default=bool(data.get('is_default')))
 db.add(a); db.commit(); db.refresh(a); return address_dict(a)

@router.delete('/addresses/{address_id}')
def delete_address(address_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 a=db.scalar(select(CustomerAddress).where(CustomerAddress.id==address_id,CustomerAddress.user_id==user.id))
 if not a: raise HTTPException(404,'Address not found')
 db.delete(a); db.commit(); return {'deleted':True}

@router.get('/cart')
def cart_get(user:User=Depends(shopper_user),db:Session=Depends(get_db),tenant_slug:str|None=None):
 tenant=resolve_public_tenant(db,tenant_slug) if tenant_slug else None
 items=get_cart(db,user.id,tenant.id if tenant else None)
 subtotal=sum((money(x['price'])*x['quantity'] for x in items),Decimal('0.00'))
 return {'items':items,'subtotal':str(subtotal),'item_count':sum(x['quantity'] for x in items),'tenant_id':tenant.id if tenant else None}

@router.post('/cart/items')
def cart_add(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 pid=data.get('product_id'); vid=data.get('variant_id'); qty=int(data.get('quantity',1))
 if qty<1 or qty>50: raise HTTPException(400,'Quantity must be between 1 and 50')
 p=db.scalar(select(Product).where(Product.id==pid,Product.is_published.is_(True),Product.status=='approved',Product.is_archived.is_(False)))
 if not p: raise HTTPException(404,'Product is not available in a retailer store')
 product_tenant_id=effective_product_tenant_id(db,p)
 tenant_slug=str(data.get('tenant_slug') or '').strip() or None
 tenant=resolve_public_tenant(db,tenant_slug) if tenant_slug else (db.get(Tenant,product_tenant_id) if product_tenant_id else None)
 if not tenant or (product_tenant_id and tenant.id!=product_tenant_id) or (not product_tenant_id and p.retailer_id!=tenant.owner_user_id) or tenant.status!='active': raise HTTPException(404,'Product is not available in this store')
 if vid and not db.scalar(select(ProductVariant).where(ProductVariant.id==vid,ProductVariant.product_id==pid,cart_variant_tenant_scope(tenant.id),ProductVariant.is_active.is_(True))): raise HTTPException(400,'Invalid product variant')
 row=db.scalar(select(ShoppingCartItem).where(ShoppingCartItem.user_id==user.id,ShoppingCartItem.tenant_id==tenant.id,ShoppingCartItem.product_id==pid,ShoppingCartItem.variant_id==vid))
 if row:
  row.quantity=min(50,row.quantity+qty)
  event_type='cart_quantity_updated'
 else:
  row=ShoppingCartItem(user_id=user.id,tenant_id=tenant.id,product_id=pid,variant_id=vid,quantity=qty); db.add(row)
  event_type='cart_added'
 record_commerce_activity(db,user,event_type,p,db.get(ProductVariant,vid) if vid else None,row.quantity)
 db.commit(); return cart_get(user=user,db=db,tenant_slug=tenant.slug)

@router.patch('/cart/items/{item_id}')
def cart_update(item_id:str,data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db),tenant_slug:str|None=None):
 tenant=resolve_public_tenant(db,tenant_slug) if tenant_slug else None
 filters=[ShoppingCartItem.id==item_id,ShoppingCartItem.user_id==user.id]
 if tenant: filters.append(ShoppingCartItem.tenant_id==tenant.id)
 row=db.scalar(select(ShoppingCartItem).where(*filters))
 if not row: raise HTTPException(404,'Cart item not found')
 qty=int(data.get('quantity',0))
 if qty<1 or qty>50: raise HTTPException(400,'Quantity must be between 1 and 50')
 row.quantity=qty
 product=db.get(Product,row.product_id); variant=db.get(ProductVariant,row.variant_id) if row.variant_id else None
 record_commerce_activity(db,user,'cart_quantity_updated',product,variant,row.quantity)
 db.commit(); return cart_get(user,db,tenant.slug if tenant else None)

@router.delete('/cart/items/{item_id}')
def cart_remove(item_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db),tenant_slug:str|None=None):
 tenant=resolve_public_tenant(db,tenant_slug) if tenant_slug else None
 filters=[ShoppingCartItem.id==item_id,ShoppingCartItem.user_id==user.id]
 if tenant: filters.append(ShoppingCartItem.tenant_id==tenant.id)
 row=db.scalar(select(ShoppingCartItem).where(*filters))
 if not row: raise HTTPException(404,'Cart item not found')
 product=db.get(Product,row.product_id); variant=db.get(ProductVariant,row.variant_id) if row.variant_id else None
 record_commerce_activity(db,user,'cart_removed',product,variant,row.quantity)
 db.delete(row); db.commit(); return cart_get(user,db,tenant.slug if tenant else None)

@router.get('/wishlist')
def wishlist_get(user:User=Depends(shopper_user),db:Session=Depends(get_db),tenant_slug:str|None=None):
 tenant=resolve_public_tenant(db,tenant_slug) if tenant_slug else None
 query=select(WishlistItem.product_id).where(WishlistItem.user_id==user.id)
 if tenant: query=query.where(WishlistItem.tenant_id==tenant.id)
 ids=db.scalars(query).all()
 return {'product_ids':ids}
@router.post('/wishlist/{product_id}')
def wishlist_toggle(product_id:str,data:dict|None=None,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 tenant_slug=str((data or {}).get('tenant_slug') or '').strip() or None
 tenant=resolve_public_tenant(db,tenant_slug) if tenant_slug else None
 p=db.scalar(select(Product).where(Product.id==product_id,Product.is_published.is_(True),Product.status=='approved'))
 if not p or not p.tenant_id or (tenant and p.tenant_id!=tenant.id): raise HTTPException(404,'Product not found')
 tenant=db.get(Tenant,p.tenant_id)
 row=db.scalar(select(WishlistItem).where(WishlistItem.user_id==user.id,WishlistItem.tenant_id==tenant.id,WishlistItem.product_id==product_id))
 if row:
  db.delete(row); saved=False; event_type='wishlist_removed'
 else:
  db.add(WishlistItem(user_id=user.id,tenant_id=tenant.id,product_id=product_id)); saved=True; event_type='wishlist_added'
 record_commerce_activity(db,user,event_type,p,quantity=1)
 db.commit(); return {'saved':saved}

@router.post('/checkout')
def checkout(data:dict,user:User|None=Depends(optional_current_user),db:Session=Depends(get_db),idempotency_key:str=Header(...,alias='Idempotency-Key')):
 if user and user.role.code not in ('customer','admin','end_user','staff','manager','super_admin'):
  raise HTTPException(403,'This account cannot place marketplace orders.')
 if not idempotency_key or len(idempotency_key)>100: raise HTTPException(400,'A valid Idempotency-Key is required.')
 existing=db.scalar(select(RetailOrder).where(RetailOrder.idempotency_key==idempotency_key))
 if existing:
  if existing.user_id:
   if not user or existing.user_id!=user.id: raise HTTPException(404,'Order not found.')
  else:
   supplied=str(data.get('guest_access_token') or '')
   expected=hashlib.sha256(supplied.encode()).hexdigest() if supplied else ''
   if user or not existing.guest_access_token_hash or not hmac.compare_digest(expected,existing.guest_access_token_hash): raise HTTPException(404,'Order not found.')
  result=order_dict(existing,db)
  if not existing.user_id: result['guest_access_token']=str(data.get('guest_access_token'))
  pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==existing.id))
  if pay and pay.gateway=='razorpay' and pay.gateway_order_id and existing.payment_status=='pending':
   creds=menmozhi_credentials(db)
   result['razorpay']={'key_id':creds['key_id'],'order_id':pay.gateway_order_id,'amount':int(money(pay.amount)*100),'currency':pay.currency}
  return result
 method=str(data.get('payment_method','razorpay')).lower()
 if method not in ('razorpay','cod'): raise HTTPException(400,'Unsupported payment method')
 commerce={}
 notes=str(data.get('notes') or '').strip() or None
 if notes and len(notes)>1000: raise HTTPException(400,'Customer instructions must be 1,000 characters or fewer')
 buyer_gst_requested=bool(data.get('buyer_gst_requested'))
 buyer_gstin=str(data.get('buyer_gstin') or '').strip().upper() or None
 buyer_gst_name=str(data.get('buyer_gst_name') or '').strip() or None
 gstin_pattern=r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$'
 if buyer_gst_requested:
  if not buyer_gstin or not re.fullmatch(gstin_pattern,buyer_gstin):
   raise HTTPException(400,'Enter a valid 15-character GSTIN or turn off GST invoice details.')
  if not buyer_gst_name or len(buyer_gst_name)>160:
   raise HTTPException(400,'Enter the registered billing name for the GST invoice.')
 else:
  buyer_gstin=None
  buyer_gst_name=None
 address_id=data.get('address_id')
 if user:
  a=db.scalar(select(CustomerAddress).where(CustomerAddress.id==address_id,CustomerAddress.user_id==user.id))
  if not a: raise HTTPException(400,'Select a valid delivery address')
  address_snapshot={k:getattr(a,k) for k in ['recipient_name','phone','line1','line2','city','state','pincode','country']}
  all_cart=db.scalars(select(ShoppingCartItem).where(ShoppingCartItem.user_id==user.id)).all()
 else:
  guest_address=data.get('address') or {}
  required=('recipient_name','phone','line1','city','state','pincode')
  if any(not str(guest_address.get(k) or '').strip() for k in required): raise HTTPException(400,'Enter your name, mobile number and complete delivery address to continue.')
  address_snapshot={k:str(guest_address.get(k) or '').strip() for k in ('recipient_name','phone','line1','line2','city','state','pincode','country')}
  address_snapshot['country']=address_snapshot.get('country') or 'India'
  if len(address_snapshot['recipient_name'])>160 or len(address_snapshot['phone'])>30 or len(address_snapshot['line1'])>255 or len(address_snapshot['city'])>100 or len(address_snapshot['state'])>100 or len(address_snapshot['pincode'])>12: raise HTTPException(400,'One or more delivery address fields are too long.')
  guest_rows=data.get('items') or []
  if not isinstance(guest_rows,list) or not guest_rows or len(guest_rows)>100: raise HTTPException(400,'Your cart is empty or contains too many items.')
  all_cart=[]
  for item in guest_rows:
   try: pid=str(item.get('product_id') or item.get('id')); qty=int(item.get('quantity',1)); vid=item.get('variant_id') or None
   except Exception: raise HTTPException(400,'Invalid guest cart item.')
   if not pid or qty<1 or qty>50: raise HTTPException(400,'Cart quantity must be between 1 and 50.')
   all_cart.append(SimpleNamespace(id=None,product_id=pid,variant_id=vid,quantity=qty,tenant_id=None))
 if not all_cart: raise HTTPException(400,'Your cart is empty')
 all_products={ci.product_id:db.get(Product,ci.product_id) for ci in all_cart}
 if any(not p or p.is_archived for p in all_products.values()): raise HTTPException(409,'A cart product is no longer available')
 requested_slug=str(data.get('tenant_slug') or '').strip() or None
 requested_tenant=resolve_public_tenant(db,requested_slug) if requested_slug else None
 product_tenant_ids={effective_product_tenant_id(db,p) for p in all_products.values() if p and effective_product_tenant_id(db,p)}
 if len(product_tenant_ids)>1:
  raise HTTPException(409,'Your cart contains products from multiple stores. Open one retailer storefront and checkout that store separately.')
 # Resolve the retailer from the actual cart products. This prevents a stale tenant query parameter from hiding otherwise valid cart items.
 actual_cart_tenant_id=next(iter(product_tenant_ids)) if len(product_tenant_ids)==1 else None
 if requested_tenant and actual_cart_tenant_id and requested_tenant.id!=actual_cart_tenant_id:
  tenant_id=actual_cart_tenant_id
 elif requested_tenant:
  tenant_id=requested_tenant.id
 else:
  tenant_id=actual_cart_tenant_id
 if not tenant_id:
  raise HTTPException(409,'This cart is not linked to a retailer store. Please add products from a retailer storefront again.')
 tenant=db.get(Tenant,tenant_id)
 if not tenant or tenant.status!='active': raise HTTPException(404,'Retailer store is unavailable.')
 if tenant.id not in product_tenant_ids:
  raise HTTPException(409,'Your cart has no products from the selected retailer store.')
 cart=cart_items_for_tenant(all_cart,all_products,tenant.id,db=db)
 cart_products={ci.product_id:all_products[ci.product_id] for ci in cart}
 seller_id=tenant.owner_user_id
 seller_profile=db.scalar(select(MarketplaceSellerProfile).where(MarketplaceSellerProfile.tenant_id==tenant.id))
 legacy_business_profile=tenant_setting(db,tenant.id,'business_profile',{})
 seller_gstin=(seller_profile.gstin if seller_profile.gst_registered else None) if seller_profile else legacy_business_profile.get('gstin')
 seller_gst_registered=bool(seller_gstin)
 commerce=tenant_setting(db,tenant.id,'commerce_settings',{})
 cod_enabled=bool(commerce.get('cod_enabled',settings.COD_ENABLED))
 if method=='cod' and not cod_enabled: raise HTTPException(400,'Cash on Delivery is not enabled for this store.')
 db.flush(); subtotal=Decimal('0.00'); tax_total=Decimal('0.00'); lines=[]; preferred_branch_id=data.get('branch_id')
 if preferred_branch_id and not db.scalar(select(Branch.id).where(
  Branch.id==preferred_branch_id,Branch.is_active.is_(True),Branch.tenant_id==tenant.id
 )):
  raise HTTPException(400,'Select an active branch in this retailer store.')
 for ci in cart:
  p=db.scalar(select(Product).where(Product.id==ci.product_id,Product.is_published.is_(True),Product.status=='approved',Product.is_archived.is_(False)).with_for_update())
  v=db.get(ProductVariant,ci.variant_id) if ci.variant_id else None
  if not p or (ci.variant_id and (not v or v.product_id!=p.id or not v.is_active)): raise HTTPException(409,'A cart product or variant is no longer available')
  if effective_product_tenant_id(db,p) != tenant.id: raise HTTPException(409,'Cart products must belong to this retailer store')
  if method=='cod' and not cod_is_available(commerce,p): raise HTTPException(400,f'Cash on Delivery is not available for {p.name}')
  price=money(v.selling_price if v and v.selling_price is not None else (p.discount_price or p.selling_price))
  try:
   allocations=allocate_inventory_across_branches(db,p.id,ci.variant_id,ci.quantity,preferred_branch_id)
  except HTTPException as exc:
   if exc.status_code==409:
    raise HTTPException(409,f'Insufficient stock for {p.name} across available branches; update the quantity or remove this item')
   raise
  line=price*ci.quantity; tax=(line*Decimal(str(p.tax_rate))/Decimal('100')).quantize(CENT) if seller_gst_registered else Decimal('0.00')
  subtotal+=line; tax_total+=tax; lines.append((ci,p,v,allocations,price,tax,line))
 fulfilment_branch_ids={inv.branch_id for ci,p,v,allocations,price,tax,line in lines for inv,allocated_qty in allocations if inv.branch_id}
 has_unassigned_inventory=any(inv.branch_id is None for ci,p,v,allocations,price,tax,line in lines for inv,allocated_qty in allocations)
 order_branch_id=next(iter(fulfilment_branch_ids)) if len(fulfilment_branch_ids)==1 and not has_unassigned_inventory else None
 base_shipping=money(commerce.get('shipping_fee',settings.DEFAULT_SHIPPING_FEE))
 product_delivery=sum((money((p.attributes or {}).get('delivery_fee',0))*ci.quantity for ci,p,v,allocations,price,tax,line in lines),Decimal('0.00'))
 ship=base_shipping+product_delivery; discount=Decimal('0.00'); total=subtotal-discount+tax_total+ship
 guest_token=(str(data.get('guest_access_token') or '') if not user else None)
 if not user and (not guest_token or len(guest_token)<32 or len(guest_token)>200): raise HTTPException(400,'A secure guest access token is required. Please refresh checkout and try again.')
 order=RetailOrder(order_number='MMZ-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+uuid4().hex[:8].upper(),user_id=user.id if user else None,guest_name=address_snapshot['recipient_name'] if not user else None,guest_email=(str(data.get('email') or '').strip().lower() or None) if not user else None,guest_phone=address_snapshot['phone'] if not user else None,guest_access_token_hash=hashlib.sha256(guest_token.encode()).hexdigest() if guest_token else None,guest_access_expires_at=datetime.now(timezone.utc)+timedelta(days=30) if guest_token else None,retailer_id=seller_id,tenant_id=tenant.id,branch_id=order_branch_id,status='pending_payment' if method=='razorpay' else 'confirmed',payment_status='pending',payment_method=method,address_snapshot=address_snapshot,subtotal=subtotal,discount=discount,tax_amount=tax_total,shipping_amount=ship,total=total,currency='INR',idempotency_key=idempotency_key,notes=notes,buyer_gst_requested=buyer_gst_requested,buyer_gstin=buyer_gstin,buyer_gst_name=buyer_gst_name)
 if not user and (not order.guest_email or '@' not in order.guest_email or len(order.guest_email)>254): raise HTTPException(400,'Enter a valid email address for order updates and secure tracking.')
 db.add(order); db.flush()
 db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=user.id if user else None,previous_status=None,new_status=order.status,note='Order placed'))
 if buyer_gst_requested:
  db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=user.id if user else None,previous_status=None,new_status='buyer_gst_details_added',note=f'Buyer requested a GST invoice. GSTIN: {buyer_gstin}; billing name: {buyer_gst_name}.'))
 else:
  db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=user.id if user else None,previous_status=None,new_status='buyer_gst_not_requested',note='Buyer chose not to provide GST details.'))
 for ci,p,v,allocations,price,tax,line in lines:
  db.add(RetailOrderItem(order_id=order.id,product_id=p.id,variant_id=v.id if v else None,sku=v.sku if v else p.sku,product_name=p.name,quantity=ci.quantity,unit_price=price,tax_rate=p.tax_rate,tax_amount=tax,line_total=line+tax))
  for inventory,allocated_qty in allocations:
   inventory.reserved_quantity+=allocated_qty
   db.add(OrderInventoryReservation(order_id=order.id,inventory_id=inventory.id,quantity=allocated_qty,status='reserved'))
 db.flush()
 record_order_activity(db,order,'cod_opted' if method=='cod' else 'checkout_started')
 if method=='razorpay':
  payment_mode=(settings.PAYMENT_MODE or 'simulation').lower()
  try:
   # Prefer the retailer's explicitly selected Demo/Test or Live account.
   # Simulation is only a local-development fallback when no retailer account
   # has been configured; it never overrides stored gateway credentials.
   creds=menmozhi_credentials(db)
   gateway_mode='razorpay_test' if creds['mode']=='test' else 'razorpay_live'
  except HTTPException as gateway_error:
   if (gateway_error.status_code==503 and 'not configured' in str(gateway_error.detail).lower()
       and payment_mode=='simulation' and settings.APP_ENV.lower()!='production'):
    creds=None
    gateway_mode='simulation'
   else:
    raise
  if gateway_mode=='razorpay_live' and settings.APP_ENV.lower()!='production':
   raise HTTPException(503,'Live retailer Razorpay checkout requires APP_ENV=production')
  if gateway_mode=='simulation':
   gateway_id='SIM-'+uuid4().hex.upper()
   pay=RetailPayment(order_id=order.id,gateway='simulation',gateway_order_id=gateway_id,amount=total,currency='INR',status='created',raw_payload={'mode':'simulation','not_a_real_payment':True})
   db.add(pay)
   if user:
    for ci in cart: db.delete(ci)
   db.commit(); db.refresh(order)
   result=order_dict(order,db); result['guest_access_token']=guest_token; result['guest_tracking_url']=('/guest/order/'+order.id) if guest_token else None; result['payment']={'mode':'simulation','simulation_id':gateway_id,'amount':int(total*100),'currency':'INR','message':'Simulation only. No money will be collected.'}; return result
  creds=creds or menmozhi_credentials(db)
  if not creds['webhook_secret']: raise HTTPException(503,'Configure the platform Razorpay webhook secret in the backend .env before enabling gateway payments')
  try:
   resp=requests.post(f"{creds['api_base_url']}/v1/orders",auth=(creds['key_id'],creds['key_secret']),json={'amount':int(total*100),'currency':'INR','receipt':order.order_number,'notes':{'order_id':order.id,'retailer_id':seller_id or ''}},timeout=20)
   resp.raise_for_status()
   gateway=resp.json()
   if not gateway.get('id') or not gateway.get('amount') or not gateway.get('currency'):
    raise ValueError('Gateway response is missing required order fields')
  except requests.RequestException as exc:
   db.rollback()
   response=getattr(exc,'response',None)
   status=getattr(response,'status_code',None)
   gateway_code=None
   gateway_description=None
   if response is not None:
    try:
     payload=response.json()
     gateway_error=payload.get('error') if isinstance(payload,dict) else None
     if isinstance(gateway_error,dict):
      gateway_code=str(gateway_error.get('code') or '')[:80] or None
      gateway_description=str(gateway_error.get('description') or gateway_error.get('reason') or '')[:240] or None
    except (ValueError, TypeError):
     pass
   logger.exception("Razorpay order creation failed order_id=%s gateway_status=%s gateway_code=%s gateway_description=%s",order.id,status,gateway_code,gateway_description)
   detail=f"Razorpay could not create the payment order (gateway status: {status or 'connection error'})."
   if gateway_code: detail+=f" Error code: {gateway_code}."
   if gateway_description: detail+=f" {gateway_description}"
   raise HTTPException(502, detail+" Please retry or contact the store.") from exc
  except (ValueError, KeyError) as exc:
   db.rollback()
   logger.exception("Invalid Razorpay order response order_id=%s",order.id)
   raise HTTPException(502,"Razorpay returned an invalid payment order response. Please retry.") from exc
  pay=RetailPayment(order_id=order.id,gateway='razorpay',gateway_order_id=gateway['id'],amount=total,currency='INR',status='created'); db.add(pay)
  if user:
      for ci in cart: db.delete(ci)
  db.commit(); db.refresh(order)
  result=order_dict(order,db); result['guest_access_token']=guest_token; result['guest_tracking_url']=('/guest/order/'+order.id) if guest_token else None; result['razorpay']={'key_id':creds['key_id'],'order_id':gateway['id'],'amount':gateway['amount'],'currency':gateway['currency'],'mode':gateway_mode}; return result
 # COD is confirmed but deliberately unpaid
 if user:
     for ci in cart: db.delete(ci)
 db.commit(); db.refresh(order); notify_new_order(db, order, 'order_placed'); result=order_dict(order,db); result['guest_access_token']=guest_token; result['guest_tracking_url']=('/guest/order/'+order.id) if guest_token else None; return result

def guest_order_for_token(db, order_id, token):
 if not token or len(token)>200: raise HTTPException(404,'Order not found.')
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id.is_(None)))
 if not order or not order.guest_access_token_hash or not order.guest_access_expires_at: raise HTTPException(404,'Order not found.')
 expiry=order.guest_access_expires_at
 if expiry.tzinfo is None: expiry=expiry.replace(tzinfo=timezone.utc)
 supplied=hashlib.sha256(token.encode()).hexdigest()
 if expiry<=datetime.now(timezone.utc) or not hmac.compare_digest(supplied,order.guest_access_token_hash):
  raise HTTPException(404,'Order not found.')
 return order


@router.get('/guest/orders/{order_id}')
def guest_order_status(order_id:str,guest_token:str=Header(...,alias='X-Guest-Access-Token'),db:Session=Depends(get_db)):
 order=guest_order_for_token(db,order_id,guest_token)
 return order_dict(order,db)


@router.post('/guest/payments/verify')
def guest_verify_payment(data:dict,db:Session=Depends(get_db)):
 order=guest_order_for_token(db,str(data.get('order_id') or ''),str(data.get('guest_access_token') or ''))
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay or pay.gateway!='razorpay': raise HTTPException(404,'Payment not found')
 payment_id=str(data.get('razorpay_payment_id') or '')
 if not payment_id: raise HTTPException(400,'Payment reference is required')
 if pay.gateway_payment_id and pay.gateway_payment_id!=payment_id: raise HTTPException(409,'This order is already linked to a different payment')
 creds=menmozhi_credentials(db)
 signature=hmac.new(creds['key_secret'].encode(),f"{pay.gateway_order_id}|{payment_id}".encode(),hashlib.sha256).hexdigest()
 if not hmac.compare_digest(signature,str(data.get('razorpay_signature') or '')): raise HTTPException(400,'Payment signature verification failed')
 try:
  response=requests.get(f"{creds['api_base_url']}/v1/payments/{payment_id}",auth=(creds['key_id'],creds['key_secret']),timeout=15);response.raise_for_status();gateway_payment=response.json()
 except Exception: raise HTTPException(502,'Unable to confirm payment status with Razorpay; order remains pending')
 if gateway_payment.get('order_id')!=pay.gateway_order_id or int(gateway_payment.get('amount',-1))!=int(money(pay.amount)*100) or gateway_payment.get('currency')!=pay.currency or gateway_payment.get('status')!='captured':
  raise HTTPException(409,'Razorpay payment is not captured or does not match this order amount')
 if pay.status not in ('captured','partially_refunded','refunded'):
  pay.gateway_payment_id=payment_id;pay.status='captured';order.payment_status='paid';previous=order.status;order.status='confirmed'
  append_order_status(db,order,None,'confirmed',f'Guest payment captured; status changed from {previous} to confirmed',previous_status=previous)
  record_order_activity(db,order,'purchase_succeeded')
  for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inventory=db.scalar(select(Inventory).where(Inventory.id==reservation.inventory_id).with_for_update())
   if inventory: inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity);inventory.quantity=max(0,inventory.quantity-reservation.quantity)
   reservation.status='consumed'
  ensure_invoice(db,order);record_marketplace_sale_ledger(db,order);db.commit();notify_new_order(db,order,'order_placed')
 return {'verified':True,'order':order_dict(order,db)}


@router.post('/guest/payments/abandoned')
def guest_abandon_payment(data:dict,db:Session=Depends(get_db)):
 order=guest_order_for_token(db,str(data.get('order_id') or ''),str(data.get('guest_access_token') or ''))
 if order.payment_method!='razorpay' or order.payment_status!='pending': raise HTTPException(409,'Only pending online-payment orders can be marked as abandoned')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay or pay.status in ('captured','failed','refunded','partially_refunded'): raise HTTPException(409,'This payment is no longer pending')
 record_order_activity(db,order,'payment_abandoned');db.commit();return {'recorded':True,'order_id':order.id}


@router.post('/guest/payments/simulate')
def guest_simulate_payment(data:dict,db:Session=Depends(get_db)):
 if (settings.PAYMENT_MODE or '').lower()!='simulation' or settings.APP_ENV.lower()=='production': raise HTTPException(404,'Payment simulation is disabled')
 order=guest_order_for_token(db,str(data.get('order_id') or ''),str(data.get('guest_access_token') or ''))
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id,RetailPayment.gateway=='simulation').with_for_update())
 if not pay: raise HTTPException(404,'Simulation payment not found')
 outcome=str(data.get('outcome','success')).lower()
 if outcome not in ('success','failure'): raise HTTPException(400,'Outcome must be success or failure')
 if pay.status in ('captured','failed'): return {'simulated':True,'order':order_dict(order,db),'message':'This simulation has already been completed'}
 if outcome=='success':
  pay.status='captured';pay.gateway_payment_id='SIM-PAY-'+uuid4().hex.upper();pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'success'}
  order.payment_status='paid';previous=order.status;order.status='confirmed';append_order_status(db,order,None,'confirmed','Guest simulation payment captured',previous_status=previous)
  record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'simulation'})
  for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inventory=db.scalar(select(Inventory).where(Inventory.id==reservation.inventory_id).with_for_update())
   if inventory: inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity);inventory.quantity=max(0,inventory.quantity-reservation.quantity)
   reservation.status='consumed'
  ensure_invoice(db,order);record_marketplace_sale_ledger(db,order)
 else:
  pay.status='failed';pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'failure'}
  order.payment_status='failed';previous=order.status;order.status='payment_failed';append_order_status(db,order,None,'payment_failed','Guest simulation payment failed',previous_status=previous)
  record_order_activity(db,order,'payment_failed',{'payment_mode':'simulation'})
  for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inventory=db.scalar(select(Inventory).where(Inventory.id==reservation.inventory_id).with_for_update())
   if inventory: inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity)
   reservation.status='released'
 db.commit();db.refresh(order)
 if outcome=='success': notify_new_order(db,order,'order_placed')
 return {'simulated':True,'order':order_dict(order,db),'message':'Simulation complete; no real payment was processed'}


@router.post('/payments/verify')
def verify_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay: raise HTTPException(404,'Payment not found')
 if pay.gateway!='razorpay': raise HTTPException(400,'This payment does not use Razorpay verification')
 if pay.gateway_payment_id and pay.gateway_payment_id!=data.get('razorpay_payment_id'): raise HTTPException(409,'This order is already linked to a different payment')
 creds=menmozhi_credentials(db)
 sig=hmac.new(creds['key_secret'].encode(),f"{pay.gateway_order_id}|{data.get('razorpay_payment_id','')}".encode(),hashlib.sha256).hexdigest()
 if not hmac.compare_digest(sig,str(data.get('razorpay_signature',''))): raise HTTPException(400,'Payment signature verification failed')
 try:
  gateway_payment=requests.get(f"{creds['api_base_url']}/v1/payments/{data['razorpay_payment_id']}",auth=(creds['key_id'],creds['key_secret']),timeout=15); gateway_payment.raise_for_status(); gp=gateway_payment.json()
 except Exception: raise HTTPException(502,'Unable to confirm payment status with Razorpay; order remains pending')
 if gp.get('order_id')!=pay.gateway_order_id or int(gp.get('amount',-1))!=int(money(pay.amount)*100) or gp.get('currency')!=pay.currency or gp.get('status')!='captured': raise HTTPException(409,'Razorpay payment is not captured or does not match this order amount')
 if pay.status not in ('captured','partially_refunded','refunded'):
  pay.gateway_payment_id=data['razorpay_payment_id']; pay.status='captured'; order.payment_status='paid'; previous_status=order.status; order.status='confirmed'; pay.raw_payload={'verified_by':'checkout_signature'}
  append_order_status(db,order,user,'confirmed',f'Payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
  record_order_activity(db,order,'purchase_succeeded')
  reservations=db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all()
  for r in reservations:
   inv=db.get(Inventory,r.inventory_id)
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity); inv.quantity=max(0,inv.quantity-r.quantity)
   r.status='consumed'
  ensure_invoice(db,order)
  record_marketplace_sale_ledger(db, order)
  db.commit()
  notify_new_order(db, order, 'order_placed')
 return {'verified':True,'order':order_dict(order,db)}

@router.post('/payments/abandoned')
def abandon_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 if order.payment_method!='razorpay' or order.payment_status!='pending':
  raise HTTPException(409,'Only pending online-payment orders can be marked as abandoned')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay or pay.status in ('captured','failed','refunded','partially_refunded'):
  raise HTTPException(409,'This payment is no longer pending')
 record_order_activity(db,order,'payment_abandoned')
 db.commit()
 return {'recorded':True,'order_id':order.id}


@router.post('/payments/simulate')
def simulate_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 if (settings.PAYMENT_MODE or '').lower()!='simulation' or settings.APP_ENV.lower()=='production':
  raise HTTPException(404,'Payment simulation is disabled')
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id, RetailPayment.gateway=='simulation').with_for_update())
 if not pay: raise HTTPException(404,'Simulation payment not found')
 outcome=str(data.get('outcome','success')).lower()
 if outcome not in ('success','failure'): raise HTTPException(400,'Outcome must be success or failure')
 if pay.status in ('captured','failed'):
  return {'simulated':True,'order':order_dict(order,db),'message':'This simulation has already been completed'}
 if outcome=='success':
  pay.status='captured'; pay.gateway_payment_id='SIM-PAY-'+uuid4().hex.upper(); pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'success'}
  order.payment_status='paid'; previous_status=order.status; order.status='confirmed'
  append_order_status(db,order,user,'confirmed',f'Simulation payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
  record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'simulation'})
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.scalar(select(Inventory).where(Inventory.id==r.inventory_id).with_for_update())
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity); inv.quantity=max(0,inv.quantity-r.quantity)
   r.status='consumed'
  ensure_invoice(db,order)
 else:
  pay.status='failed'; pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'failure'}
  order.payment_status='failed'; previous_status=order.status; order.status='payment_failed'
  append_order_status(db,order,user,'payment_failed',f'Simulation payment failed; status changed from {previous_status} to payment_failed',previous_status=previous_status)
  record_order_activity(db,order,'payment_failed',{'payment_mode':'simulation'})
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.scalar(select(Inventory).where(Inventory.id==r.inventory_id).with_for_update())
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity)
   r.status='released'
 db.commit(); db.refresh(order)
 if outcome=='success': notify_new_order(db, order, 'order_placed')
 return {'simulated':True,'order':order_dict(order,db),'message':'Simulation complete; no real payment was processed'}

@router.post('/payments/webhook')
async def razorpay_webhook(request:Request,db:Session=Depends(get_db),signature:str|None=Header(None,alias='X-Razorpay-Signature')):
 raw=await request.body()
 try: event=json.loads(raw)
 except Exception: raise HTTPException(400,'Invalid Razorpay webhook payload')
 event_type=str(event.get('event') or 'unknown')
 payload=event.get('payload') or {}
 pay=None
 if event_type in ('payment.captured','payment.failed'):
  p=((payload.get('payment') or {}).get('entity') or {})
  gateway_order=p.get('order_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
 elif event_type in ('refund.processed','refund.failed'):
  refund_payload=((payload.get('refund') or {}).get('entity') or {})
  gateway_payment=refund_payload.get('payment_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_payment_id==gateway_payment).with_for_update()) if gateway_payment else None
 else:
  return {'received':True,'ignored':True}
 if not pay:
  return {'received':True,'matched':False}
 order_for_signature=db.get(RetailOrder,pay.order_id)
 if not order_for_signature:
  return {'received':True,'matched':False}
 creds=menmozhi_credentials(db)
 if not creds['webhook_secret'] or not signature: raise HTTPException(400,'Retailer webhook signature is required')
 expected=hmac.new(creds['webhook_secret'].encode(),raw,hashlib.sha256).hexdigest()
 if not hmac.compare_digest(expected,signature): raise HTTPException(400,'Invalid retailer webhook signature')
 event_id,digest=event_identity(raw,request.headers.get('X-Razorpay-Event-Id'))
 ledger,duplicate=begin_webhook(db,'razorpay_storefront',event_id,event_type,digest)
 if duplicate: return {'received':True,'duplicate':True,'event_id':event_id}
 if event_type in ('payment.captured','payment.failed'):
  p=((payload.get('payment') or {}).get('entity') or {})
  gateway_order=p.get('order_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
  if not pay:
   finish_webhook(db,ledger,'ignored','No matching storefront payment')
   return {'received':True,'matched':False}
  order=db.scalar(select(RetailOrder).where(RetailOrder.id==pay.order_id).with_for_update())
  if not order:
   finish_webhook(db,ledger,'ignored','No matching order')
   return {'received':True,'matched':False}
  if event_type=='payment.captured':
   if int(p.get('amount',0))!=int(Decimal(str(pay.amount))*100) or p.get('currency')!=pay.currency:
    finish_webhook(db,ledger,'failed','Captured payment amount or currency does not match the order')
    raise HTTPException(409,'Captured payment amount or currency does not match the order')
   if pay.status not in ('captured','partially_refunded','refunded'):
    pay.status='captured'; pay.gateway_payment_id=p.get('id'); pay.raw_payload=event
    order.payment_status='paid'; previous_status=order.status; order.status='confirmed'
    append_order_status(db,order,None,'confirmed',f'Razorpay payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
    record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'razorpay_webhook'})
    for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
     inv=db.get(Inventory,reservation.inventory_id)
     if inv:
      inv.reserved_quantity=max(0,inv.reserved_quantity-reservation.quantity)
      inv.quantity=max(0,inv.quantity-reservation.quantity)
     reservation.status='consumed'
    ensure_invoice(db,order)
    record_marketplace_sale_ledger(db, order)
   db.commit()
   if order.payment_status in ('paid','partially_refunded','refunded'):
    notify_new_order(db,order,'order_placed')
  elif event_type=='payment.failed' and pay.status not in ('captured','partially_refunded','refunded','failed'):
   pay.status='failed'; pay.raw_payload=event; order.payment_status='failed'; previous_status=order.status; order.status='payment_failed'
   append_order_status(db,order,None,'payment_failed',f'Razorpay payment failed; status changed from {previous_status} to payment_failed',previous_status=previous_status)
   record_order_activity(db,order,'payment_failed',{'payment_mode':'razorpay_webhook'})
   for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
    inv=db.get(Inventory,reservation.inventory_id)
    if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-reservation.quantity)
    reservation.status='released'
   db.commit()
  finish_webhook(db,ledger,'processed')
  return {'received':True,'matched':True}
 if event_type in ('refund.processed','refund.failed'):
  refund_payload=((payload.get('refund') or {}).get('entity') or {})
  gateway_refund=refund_payload.get('id')
  gateway_payment=refund_payload.get('payment_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_payment_id==gateway_payment).with_for_update()) if gateway_payment else None
  refund=db.scalar(select(RetailRefund).where(RetailRefund.gateway_refund_id==gateway_refund).with_for_update()) if gateway_refund else None
  if not refund and pay and refund_payload.get('amount') is not None:
   refund_amount=(Decimal(str(refund_payload.get('amount')))/Decimal('100')).quantize(CENT)
   refund=db.scalar(select(RetailRefund).where(RetailRefund.payment_id==pay.id,RetailRefund.amount==refund_amount,RetailRefund.gateway_refund_id.is_(None)).order_by(RetailRefund.created_at.desc()).with_for_update())
  if not pay or not refund:
   finish_webhook(db,ledger,'failed','Matching local refund record is not available yet')
   raise HTTPException(503,'Refund record is not available yet; retry the webhook')
  order=db.get(RetailOrder,pay.order_id)
  if not order:
   finish_webhook(db,ledger,'ignored','No matching order for refund')
   return {'received':True,'matched':False}
  refund.gateway_refund_id=refund.gateway_refund_id or gateway_refund
  refund.status='processed' if event_type=='refund.processed' else 'failed'
  refund.processed_at=datetime.now(timezone.utc) if refund.status=='processed' else None
  db.flush()
  processed_total=db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(
   RetailRefund.payment_id==pay.id,RetailRefund.status=='processed'
  )) or Decimal('0')
  previous_payment_status=order.payment_status
  if processed_total>=Decimal(str(pay.amount)):
   pay.status='refunded'
   order.payment_status='refunded'
  elif processed_total>0:
   pay.status='partially_refunded'
   order.payment_status='partially_refunded'
  elif event_type=='refund.failed':
   pay.status='captured'
   order.payment_status='paid'
  append_order_status(
   db,order,None,'refund_'+refund.status,
   f'Razorpay refund event {event_type}; refund {refund.id} is {refund.status}.',
   previous_status='payment_'+previous_payment_status,
  )
  adjust_marketplace_ledger_for_refund(db,order,processed_total)
  db.commit()
  finish_webhook(db,ledger,'processed')
  return {'received':True,'matched':True,'refund_status':refund.status}
 finish_webhook(db,ledger,'ignored')
 return {'received':True,'ignored':True,'event':event_type}

def notification_access(user:User=Depends(current_user),db:Session=Depends(get_db)):
 if user.role.code in ('admin','super_admin','end_user','manager','staff') or has_permission(db,user,'orders.view'):
  return user
 raise HTTPException(403,'Missing permission: orders.view')


def orders_view_access(user:User=Depends(current_user),db:Session=Depends(get_db)):
 # Retailer, current staff and legacy staff role codes can read customer orders.
 # Payment and fulfilment changes remain guarded separately by orders.manage.
 if user.role.code in ('admin','super_admin','end_user','staff','manager') or has_permission(db,user,'orders.view'):
  return user
 raise HTTPException(403,'Missing permission: orders.view')

@router.get('/admin/notifications/events')
def notification_events(user:User=Depends(notification_access),db:Session=Depends(get_db)):
 if user.role.code=='super_admin':
  topic='retail:notifications'
 else:
  tenant=tenant_for_user(db,user)
  topic=f'retail:notifications:{tenant.id}'
 initial={'connected':True,'user_id':user.id}
 db.close()
 return StreamingResponse(redis_event_stream(topic,initial),media_type='text/event-stream',
  headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no','Connection':'keep-alive'})

@router.get('/admin/notifications')
def admin_notifications(unread_only:bool=False,limit:int=50,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 q=select(OrderNotification).join(RetailOrder,RetailOrder.id==OrderNotification.order_id)
 filters=order_scope_filters(db,user)
 if filters:
  q=q.where(*filters)
 if unread_only: q=q.where(OrderNotification.is_read.is_(False))
 rows=db.scalars(q.order_by(OrderNotification.created_at.desc()).limit(min(max(limit,1),100))).all()
 unread_query=select(func.count(OrderNotification.id)).join(RetailOrder,RetailOrder.id==OrderNotification.order_id).where(OrderNotification.is_read.is_(False))
 if filters:
  unread_query=unread_query.where(*filters)
 unread=db.scalar(unread_query) or 0
 return {'items':[{'id':n.id,'order_id':n.order_id,'event':n.event,'title':n.title,'message':(n.message.replace(str((n.details or {}).get('customer') or ''),'Customer') if user.role.code!='super_admin' else n.message),'details':({**{k:v for k,v in (n.details or {}).items() if k not in ('phone','email','customer_email','address','delivery_address')},'customer':'Customer'} if user.role.code!='super_admin' else n.details),'is_read':n.is_read,'email_status':n.email_status,'whatsapp_status':n.whatsapp_status,'created_at':n.created_at} for n in rows],'unread_count':unread}

@router.patch('/admin/notifications/{notification_id}/read')
def mark_notification_read(notification_id:str,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 n=db.scalar(select(OrderNotification).join(RetailOrder,RetailOrder.id==OrderNotification.order_id).where(
  OrderNotification.id==notification_id,*order_scope_filters(db,user)
 ))
 if not n: raise HTTPException(404,'Notification not found')
 n.is_read=True; db.commit()
 return {'id':n.id,'is_read':True}

@router.post('/admin/notifications/read-all')
def mark_all_notifications_read(user:User=Depends(notification_access),db:Session=Depends(get_db)):
 scoped_order_ids=select(RetailOrder.id).where(*order_scope_filters(db,user))
 db.query(OrderNotification).filter(
  OrderNotification.is_read.is_(False),
  OrderNotification.order_id.in_(scoped_order_ids),
 ).update({OrderNotification.is_read:True},synchronize_session=False)
 db.commit(); return {'ok':True}

@router.get('/orders')
def my_orders(user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 rows=db.scalars(select(RetailOrder).where(RetailOrder.user_id==user.id).order_by(RetailOrder.created_at.desc())).all(); return [order_dict(x,db) for x in rows]
@router.get('/orders/{order_id}')
def my_order(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not o: raise HTTPException(404,'Order not found')
 return order_dict(o,db)

@router.get('/orders/{order_id}/invoice')
def download_invoice(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not order or order.payment_status not in ('paid','refunded'): raise HTTPException(404,'Invoice is not available')
 invoice=db.scalar(select(RetailInvoice).where(RetailInvoice.order_id==order.id))
 if not invoice: invoice=ensure_invoice(db,order); db.commit()
 path=Path(invoice.file_path)
 if not path.exists(): raise HTTPException(404,'Invoice file is missing')
 return FileResponse(path,media_type='application/pdf',filename=f'{invoice.invoice_number}.pdf')

def require_order_management(db,user):
 if user.role.code in ('admin','super_admin'):
  return
 if not has_permission(db,user,'orders.manage'):
  raise HTTPException(403,'Missing permission: orders.manage')


def legacy_order_scope_filters(db,user):
 if user.role.code=='super_admin':
  return []
 tenant_ids={
  value for value in (
   user.id if user.role.code=='admin' else None,
   getattr(user,'retailer_id',None),
   getattr(user,'parent_user_id',None),
  ) if value
 }
 if user.role.code in ('end_user','staff','manager') and getattr(user,'parent_user_id',None):
  parent_retailer=db.get(User,user.parent_user_id)
  if parent_retailer and parent_retailer.role.code=='admin':
   tenant_ids.update(value for value in (parent_retailer.id,getattr(parent_retailer,'retailer_id',None)) if value)
 tenant_ids=sorted(tenant_ids)
 if not tenant_ids:
  return [RetailOrder.id=='__no_matching_order__']
 buyer_account=aliased(User)
 buyer_belongs_to_tenant=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(buyer_account.retailer_id.in_(tenant_ids),buyer_account.parent_user_id.in_(tenant_ids)),
 ))
 product_belongs_to_tenant=exists(select(RetailOrderItem.id).join(
  Product,Product.id==RetailOrderItem.product_id
 ).where(RetailOrderItem.order_id==RetailOrder.id,Product.retailer_id.in_(tenant_ids)))
 branch_belongs_to_tenant=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,Branch.retailer_id.in_(tenant_ids)))
 reservation_branch_belongs_to_tenant=exists(select(OrderInventoryReservation.id)
  .join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id)
  .where(OrderInventoryReservation.order_id==RetailOrder.id,Branch.retailer_id.in_(tenant_ids)))
 legacy_owned=and_(RetailOrder.retailer_id.is_(None),or_(
  buyer_belongs_to_tenant,product_belongs_to_tenant,branch_belongs_to_tenant,reservation_branch_belongs_to_tenant))
 filters=[or_(RetailOrder.retailer_id.in_(tenant_ids),legacy_owned)]
 if user.role.code not in ('admin','super_admin'):
  branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==user.id)).all())
  if branch_ids:
   filters.append(or_(RetailOrder.branch_id.is_(None),RetailOrder.branch_id.in_(branch_ids)))
 return filters


def order_scope_filters(db,user):
 if not hasattr(user,"tenant_id"):
  return legacy_order_scope_filters(db,user)
 if user.role.code=='super_admin':
  return []
 tenant=tenant_for_user(db,user)
 owner_id=tenant.owner_user_id
 tenant_id=tenant.id
 buyer_account=aliased(User)
 buyer_matches=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(buyer_account.tenant_id==tenant_id,buyer_account.retailer_id==owner_id,buyer_account.parent_user_id==owner_id),
 ))
 buyer_conflicts=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(
   and_(buyer_account.tenant_id.is_not(None),buyer_account.tenant_id!=tenant_id),
   and_(buyer_account.retailer_id.is_not(None),buyer_account.retailer_id!=owner_id),
   and_(buyer_account.tenant_id.is_(None),buyer_account.retailer_id.is_(None),
        buyer_account.parent_user_id.is_not(None),buyer_account.parent_user_id!=owner_id),
  ),
 ))
 product_matches=exists(
  select(RetailOrderItem.id).join(Product,Product.id==RetailOrderItem.product_id).where(
   RetailOrderItem.order_id==RetailOrder.id,
   or_(Product.tenant_id==tenant_id,Product.retailer_id==owner_id),
  )
 )
 product_conflicts=exists(
  select(RetailOrderItem.id).join(Product,Product.id==RetailOrderItem.product_id).where(
   RetailOrderItem.order_id==RetailOrder.id,
   or_(
    and_(Product.tenant_id.is_not(None),Product.tenant_id!=tenant_id),
    and_(Product.tenant_id.is_(None),Product.retailer_id.is_not(None),Product.retailer_id!=owner_id),
   ),
  )
 )
 branch_matches=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,
  or_(Branch.tenant_id==tenant_id,Branch.retailer_id==owner_id),
 ))
 branch_conflicts=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,
  or_(
   and_(Branch.tenant_id.is_not(None),Branch.tenant_id!=tenant_id),
   and_(Branch.tenant_id.is_(None),Branch.retailer_id.is_not(None),Branch.retailer_id!=owner_id),
  ),
 ))
 reservation_matches=exists(
  select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id).where(
   OrderInventoryReservation.order_id==RetailOrder.id,
   or_(Branch.tenant_id==tenant_id,Branch.retailer_id==owner_id),
  )
 )
 reservation_conflicts=exists(
  select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id).where(
   OrderInventoryReservation.order_id==RetailOrder.id,
   or_(
    and_(Branch.tenant_id.is_not(None),Branch.tenant_id!=tenant_id),
    and_(Branch.tenant_id.is_(None),Branch.retailer_id.is_not(None),Branch.retailer_id!=owner_id),
   ),
  )
 )
 legacy_owned=and_(
  RetailOrder.tenant_id.is_(None),
  RetailOrder.retailer_id.is_(None),
  ~buyer_conflicts,~product_conflicts,~branch_conflicts,~reservation_conflicts,
  or_(buyer_matches,product_matches,branch_matches,reservation_matches),
 )
 current_owned=and_(
  RetailOrder.tenant_id==tenant_id,
  ~product_conflicts,~branch_conflicts,~reservation_conflicts,
 )
 legacy_retailer_owned=and_(
  RetailOrder.tenant_id.is_(None),RetailOrder.retailer_id==owner_id,
  ~product_conflicts,~branch_conflicts,~reservation_conflicts,
 )
 filters=[or_(current_owned,legacy_retailer_owned,legacy_owned)]
 if user.role.code not in ('admin','super_admin'):
  branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==user.id)).all())
  if branch_ids:
   out_of_branch_reservation=exists(
    select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
    .where(
     OrderInventoryReservation.order_id==RetailOrder.id,
     Inventory.branch_id.is_not(None),
     Inventory.branch_id.notin_(branch_ids),
    )
   )
   filters.append(or_(
    RetailOrder.branch_id.in_(branch_ids),
    and_(RetailOrder.branch_id.is_(None),~out_of_branch_reservation),
   ))
 return filters

def order_is_in_scope(db,user,order_id):
 return bool(db.scalar(select(RetailOrder.id).where(
  RetailOrder.id==order_id,*order_scope_filters(db,user)
 ).limit(1)))


def build_admin_order_query(db,user,status=None,payment_status=None,payment_method=None,date_from=None,date_to=None,search=None):
 q=select(RetailOrder,User).outerjoin(User,User.id==RetailOrder.user_id).where(*order_scope_filters(db,user))
 if status: q=q.where(RetailOrder.status==status)
 if payment_status: q=q.where(RetailOrder.payment_status==payment_status)
 if payment_method: q=q.where(RetailOrder.payment_method==payment_method)
 if date_from:
  start=datetime.combine(date_from,datetime.min.time(),tzinfo=timezone.utc)
  q=q.where(RetailOrder.created_at>=start)
 if date_to:
  end=datetime.combine(date_to+timedelta(days=1),datetime.min.time(),tzinfo=timezone.utc)
  q=q.where(RetailOrder.created_at<end)
 if search and search.strip():
  needle='%'+search.strip()+'%'
  q=q.where(or_(RetailOrder.order_number.ilike(needle),User.full_name.ilike(needle),User.email.ilike(needle),RetailOrder.guest_name.ilike(needle),RetailOrder.guest_email.ilike(needle),RetailOrder.guest_phone.ilike(needle)))
 return q


@router.get('/admin/orders')
def admin_orders(status:str|None=None,payment_status:str|None=None,payment_method:str|None=None,
 date_from:date|None=None,date_to:date|None=None,search:str|None=None,
 page:int=1,page_size:int=20,user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=build_admin_order_query(db,user,status,payment_status,payment_method,date_from,date_to,search)
 total=db.scalar(select(func.count()).select_from(q.subquery())) or 0
 rows=db.execute(q.order_by(RetailOrder.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[order_dict(order,db,seller_view=user.role.code!='super_admin') for order,customer in rows],'total':total,'page':page,'page_size':page_size,'pages':(total+page_size-1)//page_size}


def make_orders_xlsx(headers,rows):
 def column_name(number):
  result=''
  while number:
   number,remainder=divmod(number-1,26)
   result=chr(65+remainder)+result
  return result
 def cell_xml(reference,value):
  if value is None: return f'<c r="{reference}"/>'
  if isinstance(value,(int,float,Decimal)) and not isinstance(value,bool):
   return f'<c r="{reference}"><v>{value}</v></c>'
  return f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'
 all_rows=[headers]+rows
 xml_rows=[]
 for row_number,row in enumerate(all_rows,1):
  cells=''.join(cell_xml(f'{column_name(index)}{row_number}',value) for index,value in enumerate(row,1))
  xml_rows.append(f'<row r="{row_number}">{cells}</row>')
 last_cell=f'{column_name(len(headers))}{max(1,len(all_rows))}'
 worksheet=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
  '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
  '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
  f'<dimension ref="A1:{last_cell}"/><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
 output=BytesIO()
 with ZipFile(output,'w',ZIP_DEFLATED) as workbook:
  workbook.writestr('[Content_Types].xml','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>''')
  workbook.writestr('_rels/.rels','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>''')
  workbook.writestr('xl/workbook.xml','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>''')
  workbook.writestr('xl/_rels/workbook.xml.rels','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>''')
  workbook.writestr('xl/worksheets/sheet1.xml',worksheet)
 return output.getvalue()


@router.get('/admin/orders/export')
def export_admin_orders(status:str|None=None,payment_status:str|None=None,payment_method:str|None=None,
 date_from:date|None=None,date_to:date|None=None,search:str|None=None,
 user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 q=build_admin_order_query(db,user,status,payment_status,payment_method,date_from,date_to,search)
 records=db.execute(q.order_by(RetailOrder.created_at.desc())).all()
 rows=[]
 for order,customer in records:
  items=db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id==order.id)).all()
  item_summary='; '.join(f'{item.product_name} ({item.sku}) × {item.quantity}' for item in items)
  address=order.address_snapshot or {}
  delivery='Delivery details withheld from retailer export'
  created=order.created_at.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC') if order.created_at else ''
  rows.append([
   order.order_number,created,'Customer','','',
   item_summary,sum(int(item.quantity or 0) for item in items),order.subtotal,order.discount,
   order.tax_amount,order.shipping_amount,order.total,order.currency,order.payment_method,
   order.payment_status,order.status,order.retailer_id or '',order.branch_id or '',delivery,order.notes or '',
   order.buyer_gstin or '',order.buyer_gst_name or '',bool(order.buyer_gst_requested)
  ])
 headers=[
  'Order number','Created at (UTC)','Customer','Email','Phone','Items','Units',
  'Subtotal','Discount','Tax','Shipping','Total','Currency','Payment method',
  'Payment status','Fulfilment status','Retailer ID','Branch ID','Delivery address',
  'Customer instructions','Buyer GSTIN','GST billing name','GST invoice requested'
 ]
 data=make_orders_xlsx(headers,rows)
 stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
 return StreamingResponse(
  BytesIO(data),
  media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  headers={'Content-Disposition':f'attachment; filename="retail-orders-{stamp}.xlsx"'}
)


@router.patch('/admin/orders/{order_id}')
def update_order(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id):
  raise HTTPException(404,'Order not found')
 new=data.get('status')
 allowed={'processing','packed','ready_for_pickup','shipped','in_transit','delivered','collected','cancelled','returned'}
 if new not in allowed: raise HTTPException(400,'Invalid order status')
 if new=='returned' and o.status not in ('delivered','collected','shipped','in_transit'):
  raise HTTPException(409,'Only shipped, delivered or collected orders can be marked returned')
 if new=='cancelled' and o.status in ('delivered','collected','returned'):
  raise HTTPException(409,'Delivered or returned orders must use the return workflow')
 if new=='cancelled' and o.payment_status in ('pending','failed'):
  for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==o.id,OrderInventoryReservation.status=='reserved')).all():
   inventory=db.get(Inventory,reservation.inventory_id)
   if inventory: inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity)
   reservation.status='released'
 previous=o.status
 o.status=new
 refund_due=o.payment_status in ('paid','partially_refunded') and new in ('cancelled','returned')
 note=f'Fulfilment status changed from {previous} to {new}. {str(data.get("note") or "").strip()}'
 if refund_due: note+=' Payment was collected; record the customer refund from the order refund action.'
 append_order_status(db,o,user,new,note,previous_status=previous)
 db.commit()
 return order_dict(o,db)


@router.patch('/admin/orders/{order_id}/payment')
def settle_cod_payment(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 if o.payment_method!='cod' or o.payment_status!='pending': raise HTTPException(409,'Only unpaid Cash on Delivery orders can be marked paid here')
 if data.get('payment_status')!='paid': raise HTTPException(400,'Set payment_status to paid after confirming receipt')
 note=str(data.get('note') or '').strip()
 reference=str(data.get('reference') or '').strip()
 if len(note)>500 or len(reference)>120: raise HTTPException(400,'Payment note or reference is too long')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==o.id).with_for_update())
 if not pay:
  pay=RetailPayment(order_id=o.id,gateway='manual_cod',amount=o.total,currency=o.currency or 'INR',
   status='captured',raw_payload={'recorded_by':user.id,'payment_method':'cod','payment_reference':reference or None})
  db.add(pay)
 else:
  pay.status='captured'
  pay.raw_payload={**(pay.raw_payload or {}),'recorded_by':user.id,'payment_method':'cod','payment_reference':reference or None}
 previous_order_status=o.status
 o.payment_status='paid'
 if o.status=='pending_payment': o.status='confirmed'
 for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==o.id,OrderInventoryReservation.status=='reserved')).all():
  inventory=db.get(Inventory,reservation.inventory_id)
  if inventory:
   inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity)
   inventory.quantity=max(0,inventory.quantity-reservation.quantity)
  reservation.status='consumed'
 ensure_invoice(db,o)
 record_marketplace_sale_ledger(db, o)
 payment_note=f"Payment marked paid by {user.full_name} ({user.email}) via COD."
 if reference: payment_note+=f" Reference: {reference}."
 if note: payment_note+=f" Note: {note}"
 db.add(RetailOrderStatusEvent(order_id=o.id,actor_user_id=user.id,previous_status='payment_pending',new_status='payment_paid',note=payment_note))
 if o.status!=previous_order_status:
  append_order_status(db,o,user,o.status,'Order confirmed after COD collection was marked paid.',previous_status=previous_order_status)
 record_order_activity(db,o,'purchase_succeeded',{'payment_mode':'cod','manually_marked_paid':True,'payment_reference':reference or None})
 db.commit()
 return order_dict(o,db)


@router.post('/admin/orders/{order_id}/refund')
def refund_order(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 if o.payment_status not in ('paid','partially_refunded'):
  raise HTTPException(409,'Only orders with collected payment can be refunded')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==o.id).with_for_update())
 if not pay and o.payment_method!='razorpay':
  pay=RetailPayment(order_id=o.id,gateway='manual_legacy',amount=o.total,currency=o.currency or 'INR',status='captured',raw_payload={'legacy_manual_payment':True})
  db.add(pay); db.flush()
 if not pay or pay.status not in ('captured','partially_refunded'):
  raise HTTPException(409,'A captured payment record is not available for this order')
 amount=money(data.get('amount',o.total))
 reason=str(data.get('reason') or '').strip()
 method=str(data.get('refund_method') or ('gateway' if pay.gateway=='razorpay' else 'manual')).lower()
 reference=str(data.get('reference') or '').strip()
 if not reason or len(reason)>1000: raise HTTPException(400,'Enter a refund reason up to 1,000 characters')
 if amount<=0: raise HTTPException(400,'Refund amount must be greater than zero')
 if method not in ('gateway','manual'): raise HTTPException(400,'Refund method must be gateway or manual')
 if method=='manual' and not reference: raise HTTPException(400,'Enter the bank/UPI refund reference after completing the manual refund')
 if len(reference)>120: raise HTTPException(400,'Refund reference must be 120 characters or fewer')
 if method=='gateway' and (pay.gateway!='razorpay' or not pay.gateway_payment_id):
  raise HTTPException(409,'Gateway refunds are available only for captured Razorpay payments. Choose manual refund for COD or offline payments.')
 already=db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(RetailRefund.payment_id==pay.id,RetailRefund.status.notin_(['failed','cancelled']))) or Decimal('0.00')
 remaining=money(pay.amount)-money(already)
 if amount>remaining: raise HTTPException(409,f'Refund amount exceeds the remaining refundable balance of INR {remaining:.2f}')
 gateway_refund_id=None
 refund_status='processed' if method=='manual' else 'requested'
 processed_at=datetime.now(timezone.utc) if method=='manual' else None
 if method=='gateway':
  creds=menmozhi_credentials(db)
  try:
   response=requests.post(f"{creds['api_base_url']}/v1/payments/{pay.gateway_payment_id}/refund",
    auth=(creds['key_id'],creds['key_secret']),
    json={'amount':int(amount*100),'notes':{'reason':reason,'order_number':o.order_number}},timeout=20)
   response.raise_for_status()
   gateway_result=response.json()
   gateway_refund_id=gateway_result.get('id')
   raw_status=str(gateway_result.get('status') or 'pending').lower()
   refund_status='processed' if raw_status=='processed' else ('failed' if raw_status=='failed' else 'requested')
   processed_at=datetime.now(timezone.utc) if refund_status=='processed' else None
  except Exception: raise HTTPException(502,'Unable to create refund with payment gateway')
 refund=RetailRefund(payment_id=pay.id,gateway_refund_id=gateway_refund_id,amount=amount,status=refund_status,reason=reason,
  refund_method=method,reference=reference or None,actor_user_id=user.id,processed_at=processed_at)
 db.add(refund); db.flush()
 processed_total=money(db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(RetailRefund.payment_id==pay.id,RetailRefund.status=='processed')) or Decimal('0.00'))
 previous_payment_status=o.payment_status
 if processed_total>=money(pay.amount):
  pay.status='refunded'; o.payment_status='refunded'
 elif processed_total>0:
  pay.status='partially_refunded'; o.payment_status='partially_refunded'
 note=f'{method.title()} refund {amount:.2f} {refund_status} by {user.full_name} ({user.email}). Reason: {reason}.'
 if reference: note+=f' Reference: {reference}.'
 if gateway_refund_id: note+=f' Gateway refund ID: {gateway_refund_id}.'
 append_order_status(db,o,user,'refund_'+refund_status,note,previous_status='payment_'+previous_payment_status)
 record_order_activity(db,o,'refund_processed' if refund_status=='processed' else 'refund_requested',{
  'refund_id':refund.id,'refund_method':method,'refund_amount':str(amount),'refund_status':refund_status,
  'refund_reference':reference or None,'gateway_refund_id':gateway_refund_id,'actor_user_id':user.id})
 db.commit()
 return {'refund_id':refund.id,'gateway_refund_id':gateway_refund_id,'status':refund_status,
  'refund_method':method,'reference':reference or None,'amount':str(amount),
  'payment_status':o.payment_status,'refundable_balance':str(max(Decimal('0.00'),remaining-amount))}



@router.get('/orders/{order_id}/history')
def customer_order_history(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not order: raise HTTPException(404,'Order not found')
 rows=db.scalars(select(RetailOrderStatusEvent).where(RetailOrderStatusEvent.order_id==order.id).order_by(RetailOrderStatusEvent.created_at)).all()
 return {'order_id':order.id,'order_number':order.order_number,'current_status':order.status,'events':[{'id':x.id,'previous_status':x.previous_status,'status':x.new_status,'note':x.note,'created_at':x.created_at} for x in rows]}


@router.get('/admin/orders/{order_id}/history')
def admin_order_history(order_id:str,user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 order=db.get(RetailOrder,order_id)
 if not order or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 rows=db.execute(select(RetailOrderStatusEvent,User).outerjoin(User,User.id==RetailOrderStatusEvent.actor_user_id).where(RetailOrderStatusEvent.order_id==order.id).order_by(RetailOrderStatusEvent.created_at)).all()
 return {'order_id':order.id,'order_number':order.order_number,'current_status':order.status,'events':[{'id':e.id,'previous_status':e.previous_status,'status':e.new_status,'note':e.note,'actor_name':actor.full_name if actor else 'System','actor_email':actor.email if actor else None,'created_at':e.created_at} for e,actor in rows]}


@router.get('/activity')
def my_commerce_activity(page:int=1,page_size:int=30,event_type:str|None=None,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=select(CommerceActivityEvent).where(CommerceActivityEvent.user_id==user.id)
 if event_type=='wishlist': q=q.where(CommerceActivityEvent.event_type.like('wishlist_%'))
 elif event_type=='cart': q=q.where(CommerceActivityEvent.event_type.like('cart_%'))
 elif event_type: q=q.where(CommerceActivityEvent.event_type==event_type)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.scalars(q.order_by(CommerceActivityEvent.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[{'id':x.id,'event_type':x.event_type,'product_id':x.product_id,'variant_id':x.variant_id,'product_name':x.product_name,'sku':x.sku,'variant_name':x.variant_name,'quantity':x.quantity,'unit_price':str(x.unit_price) if x.unit_price is not None else None,'currency':x.currency,'created_at':x.created_at} for x in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}


@router.get('/admin/activity')
def admin_commerce_activity(page:int=1,page_size:int=30,event_type:str|None=None,query:str|None=None,
                            start_date:str|None=None,end_date:str|None=None,
                            user:User=Depends(notification_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 base=select(CommerceActivityEvent,User).join(User,User.id==CommerceActivityEvent.user_id)
 filters=[]
 if start_date:
  try: filters.append(CommerceActivityEvent.created_at>=datetime.strptime(start_date,'%Y-%m-%d').replace(tzinfo=timezone.utc))
  except ValueError: raise HTTPException(400,'Start date must use YYYY-MM-DD')
 if end_date:
  try: filters.append(CommerceActivityEvent.created_at<datetime.strptime(end_date,'%Y-%m-%d').replace(tzinfo=timezone.utc)+timedelta(days=1))
  except ValueError: raise HTTPException(400,'End date must use YYYY-MM-DD')
 if query:
  term=f'%{query.strip()}%'
  filters.append((User.full_name.ilike(term))|(User.email.ilike(term))|(User.phone.ilike(term))|(CommerceActivityEvent.product_name.ilike(term))|(CommerceActivityEvent.sku.ilike(term)))
 summary_rows=db.execute(select(CommerceActivityEvent.event_type,func.count()).join(User,User.id==CommerceActivityEvent.user_id).where(*filters).group_by(CommerceActivityEvent.event_type)).all()
 counts={kind:int(count) for kind,count in summary_rows}
 unique_customers=int(db.scalar(select(func.count(func.distinct(CommerceActivityEvent.user_id))).join(User,User.id==CommerceActivityEvent.user_id).where(*filters)) or 0)
 summary={
  'total_events':sum(counts.values()),'unique_customers':unique_customers,
  'tryon_clicks':counts.get('tryon_clicked',0),'wishlist_adds':counts.get('wishlist_added',0),
  'cart_adds':counts.get('cart_added',0),'checkout_started':counts.get('checkout_started',0),
  'cod_opted':counts.get('cod_opted',0),'payment_failures':counts.get('payment_failed',0),
  'payment_abandoned':counts.get('payment_abandoned',0),'purchases_succeeded':counts.get('purchase_succeeded',0),
 }
 q=base.where(*filters) if filters else base
 if event_type=='wishlist': q=q.where(CommerceActivityEvent.event_type.like('wishlist_%'))
 elif event_type=='cart': q=q.where(CommerceActivityEvent.event_type.like('cart_%'))
 elif event_type: q=q.where(CommerceActivityEvent.event_type==event_type)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.execute(q.order_by(CommerceActivityEvent.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {
  'items':[{'id':e.id,'event_type':e.event_type,'product_id':e.product_id,'variant_id':e.variant_id,
   'product_name':e.product_name,'sku':e.sku,'variant_name':e.variant_name,'quantity':e.quantity,
   'unit_price':str(e.unit_price) if e.unit_price is not None else None,'currency':e.currency,
   'extra_data':e.extra_data or {},'created_at':e.created_at,'user_id':shopper.id,
   'user_name':shopper.full_name,'user_email':shopper.email,'user_phone':shopper.phone,
   'user_role':shopper.role.code} for e,shopper in rows],
  'summary':summary,'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size
 }


def _issue_dict(issue,user,include_internal=False):
 return {'id':issue.id,'issue_number':issue.issue_number,'subject':issue.subject,'category':issue.category,'description':issue.description,'status':issue.status,'priority':issue.priority,'order_id':issue.order_id,'assigned_to_user_id':issue.assigned_to_user_id,'resolution_note':issue.resolution_note,'created_at':issue.created_at,'updated_at':issue.updated_at,'resolved_at':issue.resolved_at,'customer':{'id':user.id,'name':user.full_name,'email':user.email,'phone':user.phone} if user else None}


@router.get('/issues')
def customer_issues(user:User=Depends(current_user),db:Session=Depends(get_db)):
 rows=db.scalars(select(CustomerIssue).where(CustomerIssue.user_id==user.id).order_by(CustomerIssue.created_at.desc())).all()
 return [_issue_dict(x,user) for x in rows]


@router.post('/issues')
def create_customer_issue(data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 subject=str(data.get('subject','')).strip()
 description=str(data.get('description','')).strip()
 category=str(data.get('category','general')).strip().lower()
 allowed_categories={'order','delivery','payment','product','return_refund','tryon','technical','general'}
 if len(subject)<4 or len(subject)>180: raise HTTPException(400,'Issue subject must be between 4 and 180 characters')
 if len(description)<10 or len(description)>5000: raise HTTPException(400,'Issue description must be between 10 and 5000 characters')
 if category not in allowed_categories: raise HTTPException(400,'Choose a valid issue category')
 order_id=data.get('order_id')
 if order_id:
  order_query=select(RetailOrder.id).where(RetailOrder.id==order_id)
  if user.role.code=='customer': order_query=order_query.where(RetailOrder.user_id==user.id)
  if not db.scalar(order_query): raise HTTPException(404,'The selected order was not found')
 issue=CustomerIssue(issue_number='ISS-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+uuid4().hex[:7].upper(),
  user_id=user.id,order_id=order_id,subject=subject,category=category,description=description,status='open',priority='normal')
 db.add(issue); db.flush()
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=description,is_internal=False))
 db.commit()
 return _issue_dict(issue,user)


@router.get('/issues/{issue_id}')
def customer_issue_detail(issue_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
 issue=db.scalar(select(CustomerIssue).where(CustomerIssue.id==issue_id,CustomerIssue.user_id==user.id))
 if not issue: raise HTTPException(404,'Issue not found')
 messages_query=select(CustomerIssueMessage).where(CustomerIssueMessage.issue_id==issue.id)
 if user.role.code not in ('admin','super_admin'): messages_query=messages_query.where(CustomerIssueMessage.is_internal.is_(False))
 messages=db.scalars(messages_query.order_by(CustomerIssueMessage.created_at)).all()
 return {**_issue_dict(issue,user),'messages':[{'id':m.id,'message':m.message,'sender':'You' if m.sender_user_id==user.id else 'Support','created_at':m.created_at} for m in messages]}


@router.post('/issues/{issue_id}/messages')
def customer_issue_message(issue_id:str,data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 issue=db.scalar(select(CustomerIssue).where(CustomerIssue.id==issue_id,CustomerIssue.user_id==user.id).with_for_update())
 if not issue: raise HTTPException(404,'Issue not found')
 if user.role.code not in ('admin','super_admin') and issue.status in ('resolved','closed'): raise HTTPException(409,'This issue is closed. Open a new issue for further help.')
 message=str(data.get('message','')).strip()
 if len(message)<2 or len(message)>5000: raise HTTPException(400,'Message must be between 2 and 5000 characters')
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=message,is_internal=False))
 issue.status='open' if issue.status=='waiting_customer' else issue.status
 issue.updated_at=datetime.now(timezone.utc)
 db.commit()
 return {'sent':True,'issue_id':issue.id}


@router.get('/admin/issues')
def admin_issues(status:str|None=None,priority:str|None=None,page:int=1,page_size:int=25,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=select(CustomerIssue,User).join(User,User.id==CustomerIssue.user_id)
 if status: q=q.where(CustomerIssue.status==status)
 if priority: q=q.where(CustomerIssue.priority==priority)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.execute(q.order_by(CustomerIssue.updated_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[{**_issue_dict(issue,shopper),'customer':{'id':shopper.id,'name':shopper.full_name,'email':shopper.email,'phone':shopper.phone}} for issue,shopper in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}


@router.get('/admin/issues/{issue_id}')
def admin_issue_detail(issue_id:str,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 result=db.execute(select(CustomerIssue,User).join(User,User.id==CustomerIssue.user_id).where(CustomerIssue.id==issue_id)).first()
 if not result: raise HTTPException(404,'Issue not found')
 issue,shopper=result
 messages=db.execute(select(CustomerIssueMessage,User).outerjoin(User,User.id==CustomerIssueMessage.sender_user_id).where(CustomerIssueMessage.issue_id==issue.id).order_by(CustomerIssueMessage.created_at)).all()
 return {**_issue_dict(issue,shopper),'messages':[{'id':m.id,'message':m.message,'sender_name':sender.full_name if sender else 'System','sender_role':sender.role.code if sender else 'system','is_internal':m.is_internal,'created_at':m.created_at} for m,sender in messages]}


@router.post('/admin/issues/{issue_id}/messages')
def admin_issue_message(issue_id:str,data:dict,internal:bool=False,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 issue=db.get(CustomerIssue,issue_id)
 if not issue: raise HTTPException(404,'Issue not found')
 message=str(data.get('message','')).strip()
 if len(message)<2 or len(message)>5000: raise HTTPException(400,'Message must be between 2 and 5000 characters')
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=message,is_internal=bool(internal)))
 issue.updated_at=datetime.now(timezone.utc)
 db.commit()
 return {'sent':True,'issue_id':issue.id,'internal':bool(internal)}


@router.patch('/admin/issues/{issue_id}')
def update_customer_issue(issue_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 issue=db.get(CustomerIssue,issue_id)
 if not issue: raise HTTPException(404,'Issue not found')
 allowed_status={'open','in_progress','waiting_customer','resolved','closed'}
 allowed_priority={'low','normal','high','urgent'}
 previous=issue.status
 new_status=data.get('status',issue.status)
 priority=data.get('priority',issue.priority)
 if new_status not in allowed_status: raise HTTPException(400,'Invalid issue status')
 if priority not in allowed_priority: raise HTTPException(400,'Invalid issue priority')
 issue.status=new_status; issue.priority=priority
 if 'assigned_to_user_id' in data:
  assigned=data.get('assigned_to_user_id')
  if assigned and not db.get(User,assigned): raise HTTPException(404,'Assigned user not found')
  issue.assigned_to_user_id=assigned
 if 'resolution_note' in data: issue.resolution_note=str(data.get('resolution_note') or '')[:5000] or None
 if new_status in ('resolved','closed'):
  issue.resolved_at=issue.resolved_at or datetime.now(timezone.utc)
 else: issue.resolved_at=None
 issue.updated_at=datetime.now(timezone.utc)
 note=str(data.get('message','')).strip()
 if note:
  if len(note)>5000: raise HTTPException(400,'Issue note is too long')
  db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=note,is_internal=bool(data.get('internal',False))))
 elif new_status!=previous:
  db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=f'Status updated from {previous} to {new_status}.',is_internal=False))
 db.commit()
 return {'updated':True,'issue_id':issue.id,'previous_status':previous,'status':issue.status}

 if buyer_gst_requested:
  if not buyer_gstin or not re.fullmatch(gstin_pattern,buyer_gstin):
   raise HTTPException(400,'Enter a valid 15-character GSTIN or turn off GST invoice details.')
  if not buyer_gst_name or len(buyer_gst_name)>160:
   raise HTTPException(400,'Enter the registered billing name for the GST invoice.')
 else:
  buyer_gstin=None
  buyer_gst_name=None
 address_id=data.get('address_id'); a=db.scalar(select(CustomerAddress).where(CustomerAddress.id==address_id,CustomerAddress.user_id==user.id))
 if not a: raise HTTPException(400,'Select a valid delivery address')
 cart=db.scalars(select(ShoppingCartItem).where(ShoppingCartItem.user_id==user.id)).all()
 if not cart: raise HTTPException(400,'Your cart is empty')
 cart_products={ci.product_id:db.get(Product,ci.product_id) for ci in cart}
 if any(not p or p.is_archived for p in cart_products.values()): raise HTTPException(409,'A cart product is no longer available')
 seller_id=resolve_checkout_retailer_id(
  db,user,(product.retailer_id for product in cart_products.values() if product)
 )
 db.flush(); subtotal=Decimal('0.00'); tax_total=Decimal('0.00'); lines=[]; preferred_branch_id=data.get('branch_id')
 if preferred_branch_id and not db.scalar(select(Branch.id).where(Branch.id==preferred_branch_id,Branch.is_active.is_(True))):
  raise HTTPException(400,'Select an active delivery branch')
 for ci in cart:
  p=db.scalar(select(Product).where(Product.id==ci.product_id,Product.is_published.is_(True),Product.status=='approved',Product.is_archived.is_(False)).with_for_update())
  v=db.get(ProductVariant,ci.variant_id) if ci.variant_id else None
  if not p or (ci.variant_id and (not v or not v.is_active)): raise HTTPException(409,'A cart product or variant is no longer available')
  if seller_id and p.retailer_id not in (seller_id,None): raise HTTPException(409,'Cart products must belong to one retailer')
  if method=='cod' and not cod_is_available(commerce,p): raise HTTPException(400,f'Cash on Delivery is not available for {p.name}')
  price=money(v.selling_price if v and v.selling_price is not None else (p.discount_price or p.selling_price))
  try:
   allocations=allocate_inventory_across_branches(db,p.id,ci.variant_id,ci.quantity,preferred_branch_id)
  except HTTPException as exc:
   if exc.status_code==409:
    raise HTTPException(409,f'Insufficient stock for {p.name} across available branches; update the quantity or remove this item')
   raise
  line=price*ci.quantity; tax=(line*Decimal(str(p.tax_rate))/Decimal('100')).quantize(CENT)
  subtotal+=line; tax_total+=tax; lines.append((ci,p,v,allocations,price,tax,line))
 fulfilment_branch_ids={inv.branch_id for ci,p,v,allocations,price,tax,line in lines for inv,allocated_qty in allocations if inv.branch_id}
 has_unassigned_inventory=any(inv.branch_id is None for ci,p,v,allocations,price,tax,line in lines for inv,allocated_qty in allocations)
 order_branch_id=next(iter(fulfilment_branch_ids)) if len(fulfilment_branch_ids)==1 and not has_unassigned_inventory else None
 ship=money(commerce.get('shipping_fee',settings.DEFAULT_SHIPPING_FEE)); discount=Decimal('0.00'); total=subtotal-discount+tax_total+ship
 order=RetailOrder(order_number='MMZ-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+uuid4().hex[:8].upper(),user_id=user.id,retailer_id=seller_id,tenant_id=seller_id,branch_id=order_branch_id,status='pending_payment' if method=='razorpay' else 'confirmed',payment_status='pending',payment_method=method,address_snapshot={k:getattr(a,k) for k in ['recipient_name','phone','line1','line2','city','state','pincode','country']},subtotal=subtotal,discount=discount,tax_amount=tax_total,shipping_amount=ship,total=total,currency='INR',idempotency_key=idempotency_key,notes=notes)
 db.add(order); db.flush()
 db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=user.id,previous_status=None,new_status=order.status,note='Order placed'))
 for ci,p,v,allocations,price,tax,line in lines:
  db.add(RetailOrderItem(order_id=order.id,product_id=p.id,variant_id=v.id if v else None,sku=v.sku if v else p.sku,product_name=p.name,quantity=ci.quantity,unit_price=price,tax_rate=p.tax_rate,tax_amount=tax,line_total=line+tax))
  for inventory,allocated_qty in allocations:
   inventory.reserved_quantity+=allocated_qty
   db.add(OrderInventoryReservation(order_id=order.id,inventory_id=inventory.id,quantity=allocated_qty,status='reserved'))
 db.flush()
 record_order_activity(db,order,'cod_opted' if method=='cod' else 'checkout_started')
 if method=='razorpay':
  payment_mode=(settings.PAYMENT_MODE or 'simulation').lower()
  try:
   # Prefer the retailer's explicitly selected Demo/Test or Live account.
   # Simulation is only a local-development fallback when no retailer account
   # has been configured; it never overrides stored gateway credentials.
   creds=menmozhi_credentials(db)
   gateway_mode='razorpay_test' if creds['mode']=='test' else 'razorpay_live'
  except HTTPException as gateway_error:
   if (gateway_error.status_code==503 and 'not configured' in str(gateway_error.detail).lower()
       and payment_mode=='simulation' and settings.APP_ENV.lower()!='production'):
    creds=None
    gateway_mode='simulation'
   else:
    raise
  if gateway_mode=='razorpay_live' and settings.APP_ENV.lower()!='production':
   raise HTTPException(503,'Live retailer Razorpay checkout requires APP_ENV=production')
  if gateway_mode=='simulation':
   gateway_id='SIM-'+uuid4().hex.upper()
   pay=RetailPayment(order_id=order.id,gateway='simulation',gateway_order_id=gateway_id,amount=total,currency='INR',status='created',raw_payload={'mode':'simulation','not_a_real_payment':True})
   db.add(pay)
   if user:
       for ci in cart: db.delete(ci)
   db.commit(); db.refresh(order)
   result=order_dict(order,db); result['payment']={'mode':'simulation','simulation_id':gateway_id,'amount':int(total*100),'currency':'INR','message':'Simulation only. No money will be collected.'}; return result
  creds=creds or menmozhi_credentials(db)
  if not creds['webhook_secret']: raise HTTPException(503,'Configure the retailer Razorpay webhook secret before enabling gateway payments')
  try:
   resp=requests.post(f"{creds['api_base_url']}/v1/orders",auth=(creds['key_id'],creds['key_secret']),json={'amount':int(total*100),'currency':'INR','receipt':order.order_number,'notes':{'order_id':order.id,'retailer_id':seller_id or ''}},timeout=20); resp.raise_for_status(); gateway=resp.json()
  except Exception: db.rollback(); raise HTTPException(502,'Unable to create payment order with gateway')
  pay=RetailPayment(order_id=order.id,gateway='razorpay',gateway_order_id=gateway['id'],amount=total,currency='INR',status='created'); db.add(pay)
  if user:
      for ci in cart: db.delete(ci)
  db.commit(); db.refresh(order)
  result=order_dict(order,db); result['razorpay']={'key_id':creds['key_id'],'order_id':gateway['id'],'amount':gateway['amount'],'currency':gateway['currency'],'mode':gateway_mode}; return result
 # COD is confirmed but deliberately unpaid
 if user:
     for ci in cart: db.delete(ci)
 db.commit(); db.refresh(order); notify_new_order(db, order, 'order_placed'); return order_dict(order,db)

@router.post('/payments/verify')
def verify_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay: raise HTTPException(404,'Payment not found')
 if pay.gateway!='razorpay': raise HTTPException(400,'This payment does not use Razorpay verification')
 if pay.gateway_payment_id and pay.gateway_payment_id!=data.get('razorpay_payment_id'): raise HTTPException(409,'This order is already linked to a different payment')
 creds=menmozhi_credentials(db)
 sig=hmac.new(creds['key_secret'].encode(),f"{pay.gateway_order_id}|{data.get('razorpay_payment_id','')}".encode(),hashlib.sha256).hexdigest()
 if not hmac.compare_digest(sig,str(data.get('razorpay_signature',''))): raise HTTPException(400,'Payment signature verification failed')
 try:
  gateway_payment=requests.get(f"{creds['api_base_url']}/v1/payments/{data['razorpay_payment_id']}",auth=(creds['key_id'],creds['key_secret']),timeout=15); gateway_payment.raise_for_status(); gp=gateway_payment.json()
 except Exception: raise HTTPException(502,'Unable to confirm payment status with Razorpay; order remains pending')
 if gp.get('order_id')!=pay.gateway_order_id or int(gp.get('amount',-1))!=int(money(pay.amount)*100) or gp.get('currency')!=pay.currency or gp.get('status')!='captured': raise HTTPException(409,'Razorpay payment is not captured or does not match this order amount')
 if pay.status not in ('captured','partially_refunded','refunded'):
  pay.gateway_payment_id=data['razorpay_payment_id']; pay.status='captured'; order.payment_status='paid'; previous_status=order.status; order.status='confirmed'; pay.raw_payload={'verified_by':'checkout_signature'}
  append_order_status(db,order,user,'confirmed',f'Payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
  record_order_activity(db,order,'purchase_succeeded')
  reservations=db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all()
  for r in reservations:
   inv=db.get(Inventory,r.inventory_id)
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity); inv.quantity=max(0,inv.quantity-r.quantity)
   r.status='consumed'
  ensure_invoice(db,order)
  db.commit()
  notify_new_order(db, order, 'order_placed')
 return {'verified':True,'order':order_dict(order,db)}

@router.post('/payments/abandoned')
def abandon_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 if order.payment_method!='razorpay' or order.payment_status!='pending':
  raise HTTPException(409,'Only pending online-payment orders can be marked as abandoned')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay or pay.status in ('captured','failed','refunded','partially_refunded'):
  raise HTTPException(409,'This payment is no longer pending')
 record_order_activity(db,order,'payment_abandoned')
 db.commit()
 return {'recorded':True,'order_id':order.id}


@router.post('/payments/simulate')
def simulate_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 if (settings.PAYMENT_MODE or '').lower()!='simulation' or settings.APP_ENV.lower()=='production':
  raise HTTPException(404,'Payment simulation is disabled')
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id, RetailPayment.gateway=='simulation').with_for_update())
 if not pay: raise HTTPException(404,'Simulation payment not found')
 outcome=str(data.get('outcome','success')).lower()
 if outcome not in ('success','failure'): raise HTTPException(400,'Outcome must be success or failure')
 if pay.status in ('captured','failed'):
  return {'simulated':True,'order':order_dict(order,db),'message':'This simulation has already been completed'}
 if outcome=='success':
  pay.status='captured'; pay.gateway_payment_id='SIM-PAY-'+uuid4().hex.upper(); pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'success'}
  order.payment_status='paid'; previous_status=order.status; order.status='confirmed'
  append_order_status(db,order,user,'confirmed',f'Simulation payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
  record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'simulation'})
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.scalar(select(Inventory).where(Inventory.id==r.inventory_id).with_for_update())
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity); inv.quantity=max(0,inv.quantity-r.quantity)
   r.status='consumed'
  ensure_invoice(db,order)
 else:
  pay.status='failed'; pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'failure'}
  order.payment_status='failed'; previous_status=order.status; order.status='payment_failed'
  append_order_status(db,order,user,'payment_failed',f'Simulation payment failed; status changed from {previous_status} to payment_failed',previous_status=previous_status)
  record_order_activity(db,order,'payment_failed',{'payment_mode':'simulation'})
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.scalar(select(Inventory).where(Inventory.id==r.inventory_id).with_for_update())
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity)
   r.status='released'
 db.commit(); db.refresh(order)
 if outcome=='success': notify_new_order(db, order, 'order_placed')
 return {'simulated':True,'order':order_dict(order,db),'message':'Simulation complete; no real payment was processed'}

@router.post('/payments/webhook')
async def razorpay_webhook(request:Request,db:Session=Depends(get_db),signature:str|None=Header(None,alias='X-Razorpay-Signature')):
 raw=await request.body()
 try: event=json.loads(raw)
 except Exception: raise HTTPException(400,'Invalid Razorpay webhook payload')
 event_type=str(event.get('event') or 'unknown')
 payload=event.get('payload') or {}
 pay=None
 if event_type in ('payment.captured','payment.failed'):
  p=((payload.get('payment') or {}).get('entity') or {})
  gateway_order=p.get('order_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
 elif event_type in ('refund.processed','refund.failed'):
  refund_payload=((payload.get('refund') or {}).get('entity') or {})
  gateway_payment=refund_payload.get('payment_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_payment_id==gateway_payment).with_for_update()) if gateway_payment else None
 else:
  return {'received':True,'ignored':True}
 if not pay:
  return {'received':True,'matched':False}
 order_for_signature=db.get(RetailOrder,pay.order_id)
 if not order_for_signature:
  return {'received':True,'matched':False}
 creds=menmozhi_credentials(db)
 if not creds['webhook_secret'] or not signature: raise HTTPException(400,'Retailer webhook signature is required')
 expected=hmac.new(creds['webhook_secret'].encode(),raw,hashlib.sha256).hexdigest()
 if not hmac.compare_digest(expected,signature): raise HTTPException(400,'Invalid retailer webhook signature')
 event_id,digest=event_identity(raw,request.headers.get('X-Razorpay-Event-Id'))
 ledger,duplicate=begin_webhook(db,'razorpay_storefront',event_id,event_type,digest)
 if duplicate: return {'received':True,'duplicate':True,'event_id':event_id}
 if event_type in ('payment.captured','payment.failed'):
  p=((payload.get('payment') or {}).get('entity') or {})
  gateway_order=p.get('order_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
  if not pay:
   finish_webhook(db,ledger,'ignored','No matching storefront payment')
   return {'received':True,'matched':False}
  order=db.scalar(select(RetailOrder).where(RetailOrder.id==pay.order_id).with_for_update())
  if not order:
   finish_webhook(db,ledger,'ignored','No matching order')
   return {'received':True,'matched':False}
  if event_type=='payment.captured':
   if int(p.get('amount',0))!=int(Decimal(str(pay.amount))*100) or p.get('currency')!=pay.currency:
    finish_webhook(db,ledger,'failed','Captured payment amount or currency does not match the order')
    raise HTTPException(409,'Captured payment amount or currency does not match the order')
   if pay.status not in ('captured','partially_refunded','refunded'):
    pay.status='captured'; pay.gateway_payment_id=p.get('id'); pay.raw_payload=event
    order.payment_status='paid'; previous_status=order.status; order.status='confirmed'
    append_order_status(db,order,None,'confirmed',f'Razorpay payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
    record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'razorpay_webhook'})
    for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
     inv=db.get(Inventory,reservation.inventory_id)
     if inv:
      inv.reserved_quantity=max(0,inv.reserved_quantity-reservation.quantity)
      inv.quantity=max(0,inv.quantity-reservation.quantity)
     reservation.status='consumed'
    ensure_invoice(db,order)
   db.commit()
   if order.payment_status in ('paid','partially_refunded','refunded'):
    notify_new_order(db,order,'order_placed')
  elif event_type=='payment.failed' and pay.status not in ('captured','partially_refunded','refunded','failed'):
   pay.status='failed'; pay.raw_payload=event; order.payment_status='failed'; previous_status=order.status; order.status='payment_failed'
   append_order_status(db,order,None,'payment_failed',f'Razorpay payment failed; status changed from {previous_status} to payment_failed',previous_status=previous_status)
   record_order_activity(db,order,'payment_failed',{'payment_mode':'razorpay_webhook'})
   for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
    inv=db.get(Inventory,reservation.inventory_id)
    if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-reservation.quantity)
    reservation.status='released'
   db.commit()
  finish_webhook(db,ledger,'processed')
  return {'received':True,'matched':True}
 if event_type in ('refund.processed','refund.failed'):
  refund_payload=((payload.get('refund') or {}).get('entity') or {})
  gateway_refund=refund_payload.get('id')
  gateway_payment=refund_payload.get('payment_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_payment_id==gateway_payment).with_for_update()) if gateway_payment else None
  refund=db.scalar(select(RetailRefund).where(RetailRefund.gateway_refund_id==gateway_refund).with_for_update()) if gateway_refund else None
  if not refund and pay and refund_payload.get('amount') is not None:
   refund_amount=(Decimal(str(refund_payload.get('amount')))/Decimal('100')).quantize(CENT)
   refund=db.scalar(select(RetailRefund).where(RetailRefund.payment_id==pay.id,RetailRefund.amount==refund_amount,RetailRefund.gateway_refund_id.is_(None)).order_by(RetailRefund.created_at.desc()).with_for_update())
  if not pay or not refund:
   finish_webhook(db,ledger,'failed','Matching local refund record is not available yet')
   raise HTTPException(503,'Refund record is not available yet; retry the webhook')
  order=db.get(RetailOrder,pay.order_id)
  if not order:
   finish_webhook(db,ledger,'ignored','No matching order for refund')
   return {'received':True,'matched':False}
  refund.gateway_refund_id=refund.gateway_refund_id or gateway_refund
  refund.status='processed' if event_type=='refund.processed' else 'failed'
  db.flush()
  processed_total=db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(RetailRefund.payment_id==pay.id,RetailRefund.status=='processed')) or Decimal('0')
  previous_status=order.status
  if processed_total>=Decimal(str(pay.amount)):
   pay.status='refunded'; order.payment_status='refunded'; order.status='refunded'
  elif processed_total>0:
   pay.status='partially_refunded'; order.payment_status='partially_refunded'
   if order.status=='refunded': order.status='confirmed'
  elif event_type=='refund.failed':
   pay.status='captured'; order.payment_status='paid'
   if order.status=='refund_pending': order.status='confirmed'
  if order.status!=previous_status:
   append_order_status(db,order,None,order.status,f'Razorpay refund event {event_type}; status changed from {previous_status} to {order.status}',previous_status=previous_status)
  db.commit()
  finish_webhook(db,ledger,'processed')
  return {'received':True,'matched':True,'refund_status':refund.status}
 finish_webhook(db,ledger,'ignored')
 return {'received':True,'ignored':True,'event':event_type}

def notification_access(user:User=Depends(current_user),db:Session=Depends(get_db)):
 if user.role.code in ('admin','super_admin','end_user','manager','staff') or has_permission(db,user,'orders.view'):
  return user
 raise HTTPException(403,'Missing permission: orders.view')

@router.get('/admin/notifications/events')
def notification_events(user:User=Depends(notification_access),db:Session=Depends(get_db)):
 if user.role.code=='super_admin':
  topic='retail:notifications'
 else:
  tenant=tenant_for_user(db,user)
  topic=f'retail:notifications:{tenant.id}'
 initial={'connected':True,'user_id':user.id}
 db.close()
 return StreamingResponse(redis_event_stream(topic,initial),media_type='text/event-stream',
  headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no','Connection':'keep-alive'})

@router.get('/admin/notifications')
def admin_notifications(unread_only:bool=False,limit:int=50,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 q=select(OrderNotification).join(RetailOrder,RetailOrder.id==OrderNotification.order_id)
 filters=order_scope_filters(db,user)
 if filters:
  q=q.where(*filters)
 if unread_only: q=q.where(OrderNotification.is_read.is_(False))
 rows=db.scalars(q.order_by(OrderNotification.created_at.desc()).limit(min(max(limit,1),100))).all()
 unread_query=select(func.count(OrderNotification.id)).join(RetailOrder,RetailOrder.id==OrderNotification.order_id).where(OrderNotification.is_read.is_(False))
 if filters:
  unread_query=unread_query.where(*filters)
 unread=db.scalar(unread_query) or 0
 return {'items':[{'id':n.id,'order_id':n.order_id,'event':n.event,'title':n.title,'message':n.message,'details':n.details,'is_read':n.is_read,'email_status':n.email_status,'whatsapp_status':n.whatsapp_status,'created_at':n.created_at} for n in rows],'unread_count':unread}

@router.patch('/admin/notifications/{notification_id}/read')
def mark_notification_read(notification_id:str,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 n=db.scalar(select(OrderNotification).join(RetailOrder,RetailOrder.id==OrderNotification.order_id).where(
  OrderNotification.id==notification_id,*order_scope_filters(db,user)
 ))
 if not n: raise HTTPException(404,'Notification not found')
 n.is_read=True; db.commit()
 return {'id':n.id,'is_read':True}

@router.post('/admin/notifications/read-all')
def mark_all_notifications_read(user:User=Depends(notification_access),db:Session=Depends(get_db)):
 scoped_order_ids=select(RetailOrder.id).where(*order_scope_filters(db,user))
 db.query(OrderNotification).filter(
  OrderNotification.is_read.is_(False),
  OrderNotification.order_id.in_(scoped_order_ids),
 ).update({OrderNotification.is_read:True},synchronize_session=False)
 db.commit(); return {'ok':True}

@router.get('/orders')
def my_orders(user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 rows=db.scalars(select(RetailOrder).where(RetailOrder.user_id==user.id).order_by(RetailOrder.created_at.desc())).all(); return [order_dict(x,db) for x in rows]
@router.get('/orders/{order_id}')
def my_order(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not o: raise HTTPException(404,'Order not found')
 return order_dict(o,db)

@router.get('/orders/{order_id}/invoice')
def download_invoice(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not order or order.payment_status not in ('paid','refunded'): raise HTTPException(404,'Invoice is not available')
 invoice=db.scalar(select(RetailInvoice).where(RetailInvoice.order_id==order.id))
 if not invoice: invoice=ensure_invoice(db,order); db.commit()
 path=Path(invoice.file_path)
 if not path.exists(): raise HTTPException(404,'Invoice file is missing')
 return FileResponse(path,media_type='application/pdf',filename=f'{invoice.invoice_number}.pdf')

def require_order_management(db,user):
 if user.role.code in ('admin','super_admin'):
  return
 if not has_permission(db,user,'orders.manage'):
  raise HTTPException(403,'Missing permission: orders.manage')


def order_scope_filters(db,user):
 if not hasattr(user,"tenant_id"):
  return legacy_order_scope_filters(db,user)
 if user.role.code=='super_admin':
  return []
 tenant=tenant_for_user(db,user)
 owner_id=tenant.owner_user_id
 tenant_id=tenant.id
 buyer_account=aliased(User)
 buyer_matches=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(buyer_account.tenant_id==tenant_id,buyer_account.retailer_id==owner_id,buyer_account.parent_user_id==owner_id),
 ))
 buyer_conflicts=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(
   and_(buyer_account.tenant_id.is_not(None),buyer_account.tenant_id!=tenant_id),
   and_(buyer_account.retailer_id.is_not(None),buyer_account.retailer_id!=owner_id),
   and_(buyer_account.tenant_id.is_(None),buyer_account.retailer_id.is_(None),
        buyer_account.parent_user_id.is_not(None),buyer_account.parent_user_id!=owner_id),
  ),
 ))
 product_matches=exists(
  select(RetailOrderItem.id).join(Product,Product.id==RetailOrderItem.product_id).where(
   RetailOrderItem.order_id==RetailOrder.id,
   or_(Product.tenant_id==tenant_id,Product.retailer_id==owner_id),
  )
 )
 product_conflicts=exists(
  select(RetailOrderItem.id).join(Product,Product.id==RetailOrderItem.product_id).where(
   RetailOrderItem.order_id==RetailOrder.id,
   or_(
    and_(Product.tenant_id.is_not(None),Product.tenant_id!=tenant_id),
    and_(Product.tenant_id.is_(None),Product.retailer_id.is_not(None),Product.retailer_id!=owner_id),
   ),
  )
 )
 branch_matches=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,
  or_(Branch.tenant_id==tenant_id,Branch.retailer_id==owner_id),
 ))
 branch_conflicts=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,
  or_(
   and_(Branch.tenant_id.is_not(None),Branch.tenant_id!=tenant_id),
   and_(Branch.tenant_id.is_(None),Branch.retailer_id.is_not(None),Branch.retailer_id!=owner_id),
  ),
 ))
 reservation_matches=exists(
  select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id).where(
   OrderInventoryReservation.order_id==RetailOrder.id,
   or_(Branch.tenant_id==tenant_id,Branch.retailer_id==owner_id),
  )
 )
 reservation_conflicts=exists(
  select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id).where(
   OrderInventoryReservation.order_id==RetailOrder.id,
   or_(
    and_(Branch.tenant_id.is_not(None),Branch.tenant_id!=tenant_id),
    and_(Branch.tenant_id.is_(None),Branch.retailer_id.is_not(None),Branch.retailer_id!=owner_id),
   ),
  )
 )
 legacy_owned=and_(
  RetailOrder.tenant_id.is_(None),
  RetailOrder.retailer_id.is_(None),
  ~buyer_conflicts,~product_conflicts,~branch_conflicts,~reservation_conflicts,
  or_(buyer_matches,product_matches,branch_matches,reservation_matches),
 )
 filters=[or_(RetailOrder.tenant_id==tenant_id,and_(RetailOrder.tenant_id.is_(None),RetailOrder.retailer_id==owner_id),legacy_owned)]
 if user.role.code not in ('admin','super_admin'):
  branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==user.id)).all())
  if branch_ids:
   filters.append(or_(RetailOrder.branch_id.is_(None),RetailOrder.branch_id.in_(branch_ids)))
 return filters


def order_is_in_scope(db,user,order_id):
 return bool(db.scalar(select(RetailOrder.id).where(
  RetailOrder.id==order_id,*order_scope_filters(db,user)
 ).limit(1)))


def build_admin_order_query(db,user,status=None,payment_status=None,payment_method=None,date_from=None,date_to=None,search=None):
 q=select(RetailOrder,User).outerjoin(User,User.id==RetailOrder.user_id).where(*order_scope_filters(db,user))
 if status: q=q.where(RetailOrder.status==status)
 if payment_status: q=q.where(RetailOrder.payment_status==payment_status)
 if payment_method: q=q.where(RetailOrder.payment_method==payment_method)
 if date_from:
  start=datetime.combine(date_from,datetime.min.time(),tzinfo=timezone.utc)
  q=q.where(RetailOrder.created_at>=start)
 if date_to:
  end=datetime.combine(date_to+timedelta(days=1),datetime.min.time(),tzinfo=timezone.utc)
  q=q.where(RetailOrder.created_at<end)
 if search and search.strip():
  needle='%'+search.strip()+'%'
  q=q.where(or_(RetailOrder.order_number.ilike(needle),User.full_name.ilike(needle),User.email.ilike(needle),RetailOrder.guest_name.ilike(needle),RetailOrder.guest_email.ilike(needle),RetailOrder.guest_phone.ilike(needle)))
 return q


@router.get('/admin/orders')
def admin_orders(status:str|None=None,payment_status:str|None=None,payment_method:str|None=None,
 date_from:date|None=None,date_to:date|None=None,search:str|None=None,
 page:int=1,page_size:int=20,user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=build_admin_order_query(db,user,status,payment_status,payment_method,date_from,date_to,search)
 total=db.scalar(select(func.count()).select_from(q.subquery())) or 0
 rows=db.execute(q.order_by(RetailOrder.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[order_dict(order,db) for order,customer in rows],'total':total,'page':page,'page_size':page_size,'pages':(total+page_size-1)//page_size}


def make_orders_xlsx(headers,rows):
 def column_name(number):
  result=''
  while number:
   number,remainder=divmod(number-1,26)
   result=chr(65+remainder)+result
  return result
 def cell_xml(reference,value):
  if value is None: return f'<c r="{reference}"/>'
  if isinstance(value,(int,float,Decimal)) and not isinstance(value,bool):
   return f'<c r="{reference}"><v>{value}</v></c>'
  return f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'
 all_rows=[headers]+rows
 xml_rows=[]
 for row_number,row in enumerate(all_rows,1):
  cells=''.join(cell_xml(f'{column_name(index)}{row_number}',value) for index,value in enumerate(row,1))
  xml_rows.append(f'<row r="{row_number}">{cells}</row>')
 last_cell=f'{column_name(len(headers))}{max(1,len(all_rows))}'
 worksheet=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
  '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
  '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
  f'<dimension ref="A1:{last_cell}"/><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
 output=BytesIO()
 with ZipFile(output,'w',ZIP_DEFLATED) as workbook:
  workbook.writestr('[Content_Types].xml','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>''')
  workbook.writestr('_rels/.rels','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>''')
  workbook.writestr('xl/workbook.xml','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>''')
  workbook.writestr('xl/_rels/workbook.xml.rels','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>''')
  workbook.writestr('xl/worksheets/sheet1.xml',worksheet)
 return output.getvalue()


@router.get('/admin/orders/export')
def export_admin_orders(status:str|None=None,payment_status:str|None=None,payment_method:str|None=None,
 date_from:date|None=None,date_to:date|None=None,search:str|None=None,
 user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 q=build_admin_order_query(db,user,status,payment_status,payment_method,date_from,date_to,search)
 records=db.execute(q.order_by(RetailOrder.created_at.desc())).all()
 rows=[]
 for order,customer in records:
  items=db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id==order.id)).all()
  item_summary='; '.join(f'{item.product_name} ({item.sku}) × {item.quantity}' for item in items)
  address=order.address_snapshot or {}
  delivery=', '.join(str(address.get(key) or '') for key in ('line1','line2','city','state','pincode','country')).strip(', ')
  created=order.created_at.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC') if order.created_at else ''
  rows.append([order.order_number,created,customer.full_name if customer else (order.guest_name or address.get('recipient_name','Guest')),customer.email if customer else (order.guest_email or ''),address.get('phone') or (order.guest_phone or ''),
   item_summary,sum(int(item.quantity or 0) for item in items),order.subtotal,order.discount,
   order.tax_amount,order.shipping_amount,order.total,order.currency,order.payment_method,
   order.payment_status,order.status,order.retailer_id or '',order.branch_id or '',delivery,order.notes or ''])
 headers=['Order number','Created at (UTC)','Customer','Email','Phone','Items','Units','Subtotal','Discount','Tax','Shipping','Total','Currency','Payment method','Payment status','Fulfilment status','Retailer ID','Branch ID','Delivery address','Customer instructions']
 data=make_orders_xlsx(headers,rows)
 stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
 return StreamingResponse(BytesIO(data),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  headers={'Content-Disposition':f'attachment; filename="retail-orders-{stamp}.xlsx"'})

@router.patch('/admin/orders/{order_id}')
def update_order(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 new=data.get('status'); allowed={'processing','packed','ready_for_pickup','shipped','in_transit','delivered','collected','cancelled'}
 if new not in allowed: raise HTTPException(400,'Invalid order status')
 if new=='cancelled' and o.payment_status=='paid': raise HTTPException(409,'Paid orders require the refund workflow before cancellation')
 if new=='cancelled':
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==o.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.get(Inventory,r.inventory_id)
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity)
   r.status='released'
 previous=o.status
 o.status=new
 append_order_status(db,o,user,new,f'Fulfilment status changed from {previous} to {new}. {str(data.get("note") or "").strip()}',previous_status=previous)
 db.commit(); return order_dict(o,db)

@router.patch('/admin/orders/{order_id}/payment')
def settle_cod_payment(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 if o.payment_method!='cod' or o.payment_status!='pending': raise HTTPException(409,'Only unpaid Cash on Delivery orders can be marked paid here')
 if data.get('payment_status')!='paid': raise HTTPException(400,'Set payment_status to paid after confirming receipt')
 note=str(data.get('note') or '').strip()
 reference=str(data.get('reference') or '').strip()
 if len(note)>500 or len(reference)>120: raise HTTPException(400,'Payment note or reference is too long')
 o.payment_status='paid'
 previous_order_status=o.status
 if o.status=='pending_payment': o.status='confirmed'
 for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==o.id,OrderInventoryReservation.status=='reserved')).all():
  inventory=db.get(Inventory,reservation.inventory_id)
  if inventory:
   inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity)
   inventory.quantity=max(0,inventory.quantity-reservation.quantity)
  reservation.status='consumed'
 ensure_invoice(db,o)
 payment_note=f"Payment marked paid by {user.full_name} ({user.email}) via {o.payment_method.upper()}."
 if reference: payment_note+=f" Reference: {reference}."
 if note: payment_note+=f" Note: {note}"
 db.add(RetailOrderStatusEvent(order_id=o.id,actor_user_id=user.id,previous_status='payment_pending',new_status='payment_paid',note=payment_note))
 if o.status!=previous_order_status:
  append_order_status(db,o,user,o.status,'Order confirmed after payment was marked paid.',previous_status=previous_order_status)
 record_order_activity(db,o,'purchase_succeeded',{'payment_mode':o.payment_method,'manually_marked_paid':True,'payment_reference':reference or None})
 db.commit()
 return order_dict(o,db)

@router.post('/admin/orders/{order_id}/refund')
def refund_order(order_id:str,data:dict,user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id))
 if not o or o.payment_status!='paid': raise HTTPException(400,'Only paid orders can be refunded')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==o.id,RetailPayment.status.in_(['captured','partially_refunded'])))
 if not pay: raise HTTPException(404,'Captured payment not found')
 previous_status=o.status
 amount=money(data.get('amount',o.total)); reason=str(data.get('reason','Customer refund request')).strip()
 if amount<=0 or amount>money(o.total): raise HTTPException(400,'Invalid refund amount')
 already= db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(RetailRefund.payment_id==pay.id)) or 0
 if money(already)+amount>money(pay.amount): raise HTTPException(409,'Refund amount exceeds the remaining captured amount')
 creds=menmozhi_credentials(db)
 try:
  r=requests.post(f"{creds['api_base_url']}/v1/payments/{pay.gateway_payment_id}/refund",auth=(creds['key_id'],creds['key_secret']),json={'amount':int(amount*100),'notes':{'reason':reason,'order_number':o.order_number}},timeout=20); r.raise_for_status(); result=r.json()
 except Exception: raise HTTPException(502,'Unable to create refund with payment gateway')
 refund=RetailRefund(payment_id=pay.id,gateway_refund_id=result.get('id'),amount=amount,status=result.get('status','processed'),reason=reason); db.add(refund)
 if money(already)+amount==money(pay.amount) and result.get('status')=='processed': o.payment_status='refunded'; o.status='refunded'; pay.status='refunded'
 else: pay.status='partially_refunded'
 if result.get('status')!='processed' and money(already)+amount==money(pay.amount): o.status='refund_pending'
 if o.status!=previous_status:
  append_order_status(db,o,user,o.status,f'Refund status updated: {reason}',previous_status=previous_status)
 processed_total=money(already)+amount if result.get('status')=='processed' else money(already)
 adjust_marketplace_ledger_for_refund(db,o,processed_total)
 db.commit(); return {'refund_id':refund.id,'gateway_refund_id':refund.gateway_refund_id,'status':refund.status,'amount':str(amount)}


@router.get('/orders/{order_id}/history')
def customer_order_history(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not order: raise HTTPException(404,'Order not found')
 rows=db.scalars(select(RetailOrderStatusEvent).where(RetailOrderStatusEvent.order_id==order.id).order_by(RetailOrderStatusEvent.created_at)).all()
 return {'order_id':order.id,'order_number':order.order_number,'current_status':order.status,'events':[{'id':x.id,'previous_status':x.previous_status,'status':x.new_status,'note':x.note,'created_at':x.created_at} for x in rows]}


@router.get('/admin/orders/{order_id}/history')
def admin_order_history(order_id:str,user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 order=db.get(RetailOrder,order_id)
 if not order or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 rows=db.execute(select(RetailOrderStatusEvent,User).outerjoin(User,User.id==RetailOrderStatusEvent.actor_user_id).where(RetailOrderStatusEvent.order_id==order.id).order_by(RetailOrderStatusEvent.created_at)).all()
 return {'order_id':order.id,'order_number':order.order_number,'current_status':order.status,'events':[{'id':e.id,'previous_status':e.previous_status,'status':e.new_status,'note':e.note,'actor_name':actor.full_name if actor else 'System','actor_email':actor.email if actor else None,'created_at':e.created_at} for e,actor in rows]}


@router.get('/activity')
def my_commerce_activity(page:int=1,page_size:int=30,event_type:str|None=None,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=select(CommerceActivityEvent).where(CommerceActivityEvent.user_id==user.id)
 if event_type=='wishlist': q=q.where(CommerceActivityEvent.event_type.like('wishlist_%'))
 elif event_type=='cart': q=q.where(CommerceActivityEvent.event_type.like('cart_%'))
 elif event_type: q=q.where(CommerceActivityEvent.event_type==event_type)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.scalars(q.order_by(CommerceActivityEvent.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[{'id':x.id,'event_type':x.event_type,'product_id':x.product_id,'variant_id':x.variant_id,'product_name':x.product_name,'sku':x.sku,'variant_name':x.variant_name,'quantity':x.quantity,'unit_price':str(x.unit_price) if x.unit_price is not None else None,'currency':x.currency,'created_at':x.created_at} for x in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}


@router.get('/admin/activity')
def admin_commerce_activity(page:int=1,page_size:int=30,event_type:str|None=None,query:str|None=None,
                            start_date:str|None=None,end_date:str|None=None,
                            user:User=Depends(notification_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 base=select(CommerceActivityEvent,User).join(User,User.id==CommerceActivityEvent.user_id)
 filters=[]
 if start_date:
  try: filters.append(CommerceActivityEvent.created_at>=datetime.strptime(start_date,'%Y-%m-%d').replace(tzinfo=timezone.utc))
  except ValueError: raise HTTPException(400,'Start date must use YYYY-MM-DD')
 if end_date:
  try: filters.append(CommerceActivityEvent.created_at<datetime.strptime(end_date,'%Y-%m-%d').replace(tzinfo=timezone.utc)+timedelta(days=1))
  except ValueError: raise HTTPException(400,'End date must use YYYY-MM-DD')
 if query:
  term=f'%{query.strip()}%'
  filters.append((User.full_name.ilike(term))|(User.email.ilike(term))|(User.phone.ilike(term))|(CommerceActivityEvent.product_name.ilike(term))|(CommerceActivityEvent.sku.ilike(term)))
 summary_rows=db.execute(select(CommerceActivityEvent.event_type,func.count()).join(User,User.id==CommerceActivityEvent.user_id).where(*filters).group_by(CommerceActivityEvent.event_type)).all()
 counts={kind:int(count) for kind,count in summary_rows}
 unique_customers=int(db.scalar(select(func.count(func.distinct(CommerceActivityEvent.user_id))).join(User,User.id==CommerceActivityEvent.user_id).where(*filters)) or 0)
 summary={
  'total_events':sum(counts.values()),'unique_customers':unique_customers,
  'tryon_clicks':counts.get('tryon_clicked',0),'wishlist_adds':counts.get('wishlist_added',0),
  'cart_adds':counts.get('cart_added',0),'checkout_started':counts.get('checkout_started',0),
  'cod_opted':counts.get('cod_opted',0),'payment_failures':counts.get('payment_failed',0),
  'payment_abandoned':counts.get('payment_abandoned',0),'purchases_succeeded':counts.get('purchase_succeeded',0),
 }
 q=base.where(*filters) if filters else base
 if event_type=='wishlist': q=q.where(CommerceActivityEvent.event_type.like('wishlist_%'))
 elif event_type=='cart': q=q.where(CommerceActivityEvent.event_type.like('cart_%'))
 elif event_type: q=q.where(CommerceActivityEvent.event_type==event_type)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.execute(q.order_by(CommerceActivityEvent.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {
  'items':[{'id':e.id,'event_type':e.event_type,'product_id':e.product_id,'variant_id':e.variant_id,
   'product_name':e.product_name,'sku':e.sku,'variant_name':e.variant_name,'quantity':e.quantity,
   'unit_price':str(e.unit_price) if e.unit_price is not None else None,'currency':e.currency,
   'extra_data':e.extra_data or {},'created_at':e.created_at,'user_id':shopper.id,
   'user_name':shopper.full_name,'user_email':shopper.email,'user_phone':shopper.phone,
   'user_role':shopper.role.code} for e,shopper in rows],
  'summary':summary,'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size
 }


def _issue_dict(issue,user,include_internal=False):
 return {'id':issue.id,'issue_number':issue.issue_number,'subject':issue.subject,'category':issue.category,'description':issue.description,'status':issue.status,'priority':issue.priority,'order_id':issue.order_id,'assigned_to_user_id':issue.assigned_to_user_id,'resolution_note':issue.resolution_note,'created_at':issue.created_at,'updated_at':issue.updated_at,'resolved_at':issue.resolved_at,'customer':{'id':user.id,'name':user.full_name,'email':user.email,'phone':user.phone} if user else None}


@router.get('/issues')
def customer_issues(user:User=Depends(current_user),db:Session=Depends(get_db)):
 rows=db.scalars(select(CustomerIssue).where(CustomerIssue.user_id==user.id).order_by(CustomerIssue.created_at.desc())).all()
 return [_issue_dict(x,user) for x in rows]


@router.post('/issues')
def create_customer_issue(data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 subject=str(data.get('subject','')).strip()
 description=str(data.get('description','')).strip()
 category=str(data.get('category','general')).strip().lower()
 allowed_categories={'order','delivery','payment','product','return_refund','tryon','technical','general'}
 if len(subject)<4 or len(subject)>180: raise HTTPException(400,'Issue subject must be between 4 and 180 characters')
 if len(description)<10 or len(description)>5000: raise HTTPException(400,'Issue description must be between 10 and 5000 characters')
 if category not in allowed_categories: raise HTTPException(400,'Choose a valid issue category')
 order_id=data.get('order_id')
 if order_id:
  order_query=select(RetailOrder.id).where(RetailOrder.id==order_id)
  if user.role.code=='customer': order_query=order_query.where(RetailOrder.user_id==user.id)
  if not db.scalar(order_query): raise HTTPException(404,'The selected order was not found')
 issue=CustomerIssue(issue_number='ISS-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+uuid4().hex[:7].upper(),
  user_id=user.id,order_id=order_id,subject=subject,category=category,description=description,status='open',priority='normal')
 db.add(issue); db.flush()
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=description,is_internal=False))
 db.commit()
 return _issue_dict(issue,user)


@router.get('/issues/{issue_id}')
def customer_issue_detail(issue_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
 issue=db.scalar(select(CustomerIssue).where(CustomerIssue.id==issue_id,CustomerIssue.user_id==user.id))
 if not issue: raise HTTPException(404,'Issue not found')
 messages_query=select(CustomerIssueMessage).where(CustomerIssueMessage.issue_id==issue.id)
 if user.role.code not in ('admin','super_admin'): messages_query=messages_query.where(CustomerIssueMessage.is_internal.is_(False))
 messages=db.scalars(messages_query.order_by(CustomerIssueMessage.created_at)).all()
 return {**_issue_dict(issue,user),'messages':[{'id':m.id,'message':m.message,'sender':'You' if m.sender_user_id==user.id else 'Support','created_at':m.created_at} for m in messages]}


@router.post('/issues/{issue_id}/messages')
def customer_issue_message(issue_id:str,data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 issue=db.scalar(select(CustomerIssue).where(CustomerIssue.id==issue_id,CustomerIssue.user_id==user.id).with_for_update())
 if not issue: raise HTTPException(404,'Issue not found')
 if user.role.code not in ('admin','super_admin') and issue.status in ('resolved','closed'): raise HTTPException(409,'This issue is closed. Open a new issue for further help.')
 message=str(data.get('message','')).strip()
 if len(message)<2 or len(message)>5000: raise HTTPException(400,'Message must be between 2 and 5000 characters')
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=message,is_internal=False))
 issue.status='open' if issue.status=='waiting_customer' else issue.status
 issue.updated_at=datetime.now(timezone.utc)
 db.commit()
 return {'sent':True,'issue_id':issue.id}


@router.get('/admin/issues')
def admin_issues(status:str|None=None,priority:str|None=None,page:int=1,page_size:int=25,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=select(CustomerIssue,User).join(User,User.id==CustomerIssue.user_id)
 if status: q=q.where(CustomerIssue.status==status)
 if priority: q=q.where(CustomerIssue.priority==priority)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.execute(q.order_by(CustomerIssue.updated_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[{**_issue_dict(issue,shopper),'customer':{'id':shopper.id,'name':shopper.full_name,'email':shopper.email,'phone':shopper.phone}} for issue,shopper in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}


@router.get('/admin/issues/{issue_id}')
def admin_issue_detail(issue_id:str,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 result=db.execute(select(CustomerIssue,User).join(User,User.id==CustomerIssue.user_id).where(CustomerIssue.id==issue_id)).first()
 if not result: raise HTTPException(404,'Issue not found')
 issue,shopper=result
 messages=db.execute(select(CustomerIssueMessage,User).outerjoin(User,User.id==CustomerIssueMessage.sender_user_id).where(CustomerIssueMessage.issue_id==issue.id).order_by(CustomerIssueMessage.created_at)).all()
 return {**_issue_dict(issue,shopper),'messages':[{'id':m.id,'message':m.message,'sender_name':sender.full_name if sender else 'System','sender_role':sender.role.code if sender else 'system','is_internal':m.is_internal,'created_at':m.created_at} for m,sender in messages]}


@router.post('/admin/issues/{issue_id}/messages')
def admin_issue_message(issue_id:str,data:dict,internal:bool=False,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 issue=db.get(CustomerIssue,issue_id)
 if not issue: raise HTTPException(404,'Issue not found')
 message=str(data.get('message','')).strip()
 if len(message)<2 or len(message)>5000: raise HTTPException(400,'Message must be between 2 and 5000 characters')
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=message,is_internal=bool(internal)))
 issue.updated_at=datetime.now(timezone.utc)
 db.commit()
 return {'sent':True,'issue_id':issue.id,'internal':bool(internal)}


@router.patch('/admin/issues/{issue_id}')
def update_customer_issue(issue_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 issue=db.get(CustomerIssue,issue_id)
 if not issue: raise HTTPException(404,'Issue not found')
 allowed_status={'open','in_progress','waiting_customer','resolved','closed'}
 allowed_priority={'low','normal','high','urgent'}
 previous=issue.status
 new_status=data.get('status',issue.status)
 priority=data.get('priority',issue.priority)
 if new_status not in allowed_status: raise HTTPException(400,'Invalid issue status')
 if priority not in allowed_priority: raise HTTPException(400,'Invalid issue priority')
 issue.status=new_status; issue.priority=priority
 if 'assigned_to_user_id' in data:
  assigned=data.get('assigned_to_user_id')
  if assigned and not db.get(User,assigned): raise HTTPException(404,'Assigned user not found')
  issue.assigned_to_user_id=assigned
 if 'resolution_note' in data: issue.resolution_note=str(data.get('resolution_note') or '')[:5000] or None
 if new_status in ('resolved','closed'):
  issue.resolved_at=issue.resolved_at or datetime.now(timezone.utc)
 else: issue.resolved_at=None
 issue.updated_at=datetime.now(timezone.utc)
 note=str(data.get('message','')).strip()
 if note:
  if len(note)>5000: raise HTTPException(400,'Issue note is too long')
  db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=note,is_internal=bool(data.get('internal',False))))
 elif new_status!=previous:
  db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=f'Status updated from {previous} to {new_status}.',is_internal=False))
 db.commit()
 return {'updated':True,'issue_id':issue.id,'previous_status':previous,'status':issue.status}

 if not a: raise HTTPException(400,'Select a valid delivery address')
 cart=db.scalars(select(ShoppingCartItem).where(ShoppingCartItem.user_id==user.id)).all()
 if not cart: raise HTTPException(400,'Your cart is empty')
 cart_products={ci.product_id:db.get(Product,ci.product_id) for ci in cart}
 if any(not p or p.is_archived for p in cart_products.values()): raise HTTPException(409,'A cart product is no longer available')
 seller_id=resolve_checkout_retailer_id(
  db,user,(product.retailer_id for product in cart_products.values() if product)
 )
 db.flush(); subtotal=Decimal('0.00'); tax_total=Decimal('0.00'); lines=[]; preferred_branch_id=data.get('branch_id')
 if preferred_branch_id and not db.scalar(select(Branch.id).where(Branch.id==preferred_branch_id,Branch.is_active.is_(True))):
  raise HTTPException(400,'Select an active delivery branch')
 for ci in cart:
  p=db.scalar(select(Product).where(Product.id==ci.product_id,Product.is_published.is_(True),Product.status=='approved',Product.is_archived.is_(False)).with_for_update())
  v=db.get(ProductVariant,ci.variant_id) if ci.variant_id else None
  if not p or (ci.variant_id and (not v or not v.is_active)): raise HTTPException(409,'A cart product or variant is no longer available')
  if seller_id and p.retailer_id not in (seller_id,None): raise HTTPException(409,'Cart products must belong to one retailer')
  if method=='cod' and not cod_is_available(commerce,p): raise HTTPException(400,f'Cash on Delivery is not available for {p.name}')
  price=money(v.selling_price if v and v.selling_price is not None else (p.discount_price or p.selling_price))
  try:
   allocations=allocate_inventory_across_branches(db,p.id,ci.variant_id,ci.quantity,preferred_branch_id)
  except HTTPException as exc:
   if exc.status_code==409:
    raise HTTPException(409,f'Insufficient stock for {p.name} across available branches; update the quantity or remove this item')
   raise
  line=price*ci.quantity; tax=(line*Decimal(str(p.tax_rate))/Decimal('100')).quantize(CENT)
  subtotal+=line; tax_total+=tax; lines.append((ci,p,v,allocations,price,tax,line))
 fulfilment_branch_ids={inv.branch_id for ci,p,v,allocations,price,tax,line in lines for inv,allocated_qty in allocations if inv.branch_id}
 has_unassigned_inventory=any(inv.branch_id is None for ci,p,v,allocations,price,tax,line in lines for inv,allocated_qty in allocations)
 order_branch_id=next(iter(fulfilment_branch_ids)) if len(fulfilment_branch_ids)==1 and not has_unassigned_inventory else None
 ship=money(commerce.get('shipping_fee',settings.DEFAULT_SHIPPING_FEE)); discount=Decimal('0.00'); total=subtotal-discount+tax_total+ship
 order=RetailOrder(order_number='MMZ-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+uuid4().hex[:8].upper(),user_id=user.id,retailer_id=seller_id,tenant_id=seller_id,branch_id=order_branch_id,status='pending_payment' if method=='razorpay' else 'confirmed',payment_status='pending',payment_method=method,address_snapshot={k:getattr(a,k) for k in ['recipient_name','phone','line1','line2','city','state','pincode','country']},subtotal=subtotal,discount=discount,tax_amount=tax_total,shipping_amount=ship,total=total,currency='INR',idempotency_key=idempotency_key,notes=notes,buyer_gst_requested=buyer_gst_requested,buyer_gstin=buyer_gstin,buyer_gst_name=buyer_gst_name)
 db.add(order); db.flush()
 db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=user.id,previous_status=None,new_status=order.status,note='Order placed'))
 if buyer_gst_requested:
  db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=user.id,previous_status=None,new_status='buyer_gst_details_added',note=f'Buyer requested a GST invoice. GSTIN: {buyer_gstin}; billing name: {buyer_gst_name}.'))
 else:
  db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=user.id,previous_status=None,new_status='buyer_gst_not_requested',note='Buyer chose not to provide GST details.'))
 for ci,p,v,allocations,price,tax,line in lines:
  db.add(RetailOrderItem(order_id=order.id,product_id=p.id,variant_id=v.id if v else None,sku=v.sku if v else p.sku,product_name=p.name,quantity=ci.quantity,unit_price=price,tax_rate=p.tax_rate,tax_amount=tax,line_total=line+tax))
  for inventory,allocated_qty in allocations:
   inventory.reserved_quantity+=allocated_qty
   db.add(OrderInventoryReservation(order_id=order.id,inventory_id=inventory.id,quantity=allocated_qty,status='reserved'))
 db.flush()
 record_order_activity(db,order,'cod_opted' if method=='cod' else 'checkout_started')
 if method=='razorpay':
  payment_mode=(settings.PAYMENT_MODE or 'simulation').lower()
  try:
   # Prefer the retailer's explicitly selected Demo/Test or Live account.
   # Simulation is only a local-development fallback when no retailer account
   # has been configured; it never overrides stored gateway credentials.
   creds=menmozhi_credentials(db)
   gateway_mode='razorpay_test' if creds['mode']=='test' else 'razorpay_live'
  except HTTPException as gateway_error:
   if (gateway_error.status_code==503 and 'not configured' in str(gateway_error.detail).lower()
       and payment_mode=='simulation' and settings.APP_ENV.lower()!='production'):
    creds=None
    gateway_mode='simulation'
   else:
    raise
  if gateway_mode=='razorpay_live' and settings.APP_ENV.lower()!='production':
   raise HTTPException(503,'Live retailer Razorpay checkout requires APP_ENV=production')
  if gateway_mode=='simulation':
   gateway_id='SIM-'+uuid4().hex.upper()
   pay=RetailPayment(order_id=order.id,gateway='simulation',gateway_order_id=gateway_id,amount=total,currency='INR',status='created',raw_payload={'mode':'simulation','not_a_real_payment':True})
   db.add(pay)
   if user:
       for ci in cart: db.delete(ci)
   db.commit(); db.refresh(order)
   result=order_dict(order,db); result['payment']={'mode':'simulation','simulation_id':gateway_id,'amount':int(total*100),'currency':'INR','message':'Simulation only. No money will be collected.'}; return result
  creds=creds or menmozhi_credentials(db)
  if not creds['webhook_secret']: raise HTTPException(503,'Configure the retailer Razorpay webhook secret before enabling gateway payments')
  try:
   resp=requests.post(f"{creds['api_base_url']}/v1/orders",auth=(creds['key_id'],creds['key_secret']),json={'amount':int(total*100),'currency':'INR','receipt':order.order_number,'notes':{'order_id':order.id,'retailer_id':seller_id or ''}},timeout=20); resp.raise_for_status(); gateway=resp.json()
  except Exception: db.rollback(); raise HTTPException(502,'Unable to create payment order with gateway')
  pay=RetailPayment(order_id=order.id,gateway='razorpay',gateway_order_id=gateway['id'],amount=total,currency='INR',status='created'); db.add(pay)
  if user:
      for ci in cart: db.delete(ci)
  db.commit(); db.refresh(order)
  result=order_dict(order,db); result['razorpay']={'key_id':creds['key_id'],'order_id':gateway['id'],'amount':gateway['amount'],'currency':gateway['currency'],'mode':gateway_mode}; return result
 # COD is confirmed but deliberately unpaid
 if user:
     for ci in cart: db.delete(ci)
 db.commit(); db.refresh(order); notify_new_order(db, order, 'order_placed'); return order_dict(order,db)

@router.post('/payments/verify')
def verify_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay: raise HTTPException(404,'Payment not found')
 if pay.gateway!='razorpay': raise HTTPException(400,'This payment does not use Razorpay verification')
 if pay.gateway_payment_id and pay.gateway_payment_id!=data.get('razorpay_payment_id'): raise HTTPException(409,'This order is already linked to a different payment')
 creds=menmozhi_credentials(db)
 sig=hmac.new(creds['key_secret'].encode(),f"{pay.gateway_order_id}|{data.get('razorpay_payment_id','')}".encode(),hashlib.sha256).hexdigest()
 if not hmac.compare_digest(sig,str(data.get('razorpay_signature',''))): raise HTTPException(400,'Payment signature verification failed')
 try:
  gateway_payment=requests.get(f"{creds['api_base_url']}/v1/payments/{data['razorpay_payment_id']}",auth=(creds['key_id'],creds['key_secret']),timeout=15); gateway_payment.raise_for_status(); gp=gateway_payment.json()
 except Exception: raise HTTPException(502,'Unable to confirm payment status with Razorpay; order remains pending')
 if gp.get('order_id')!=pay.gateway_order_id or int(gp.get('amount',-1))!=int(money(pay.amount)*100) or gp.get('currency')!=pay.currency or gp.get('status')!='captured': raise HTTPException(409,'Razorpay payment is not captured or does not match this order amount')
 if pay.status not in ('captured','partially_refunded','refunded'):
  pay.gateway_payment_id=data['razorpay_payment_id']; pay.status='captured'; order.payment_status='paid'; previous_status=order.status; order.status='confirmed'; pay.raw_payload={'verified_by':'checkout_signature'}
  append_order_status(db,order,user,'confirmed',f'Payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
  record_order_activity(db,order,'purchase_succeeded')
  reservations=db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all()
  for r in reservations:
   inv=db.get(Inventory,r.inventory_id)
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity); inv.quantity=max(0,inv.quantity-r.quantity)
   r.status='consumed'
  ensure_invoice(db,order)
  db.commit()
  notify_new_order(db, order, 'order_placed')
 return {'verified':True,'order':order_dict(order,db)}

@router.post('/payments/abandoned')
def abandon_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 if order.payment_method!='razorpay' or order.payment_status!='pending':
  raise HTTPException(409,'Only pending online-payment orders can be marked as abandoned')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay or pay.status in ('captured','failed','refunded','partially_refunded'):
  raise HTTPException(409,'This payment is no longer pending')
 record_order_activity(db,order,'payment_abandoned')
 db.commit()
 return {'recorded':True,'order_id':order.id}


@router.post('/payments/simulate')
def simulate_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 if (settings.PAYMENT_MODE or '').lower()!='simulation' or settings.APP_ENV.lower()=='production':
  raise HTTPException(404,'Payment simulation is disabled')
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id, RetailPayment.gateway=='simulation').with_for_update())
 if not pay: raise HTTPException(404,'Simulation payment not found')
 outcome=str(data.get('outcome','success')).lower()
 if outcome not in ('success','failure'): raise HTTPException(400,'Outcome must be success or failure')
 if pay.status in ('captured','failed'):
  return {'simulated':True,'order':order_dict(order,db),'message':'This simulation has already been completed'}
 if outcome=='success':
  pay.status='captured'; pay.gateway_payment_id='SIM-PAY-'+uuid4().hex.upper(); pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'success'}
  order.payment_status='paid'; previous_status=order.status; order.status='confirmed'
  append_order_status(db,order,user,'confirmed',f'Simulation payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
  record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'simulation'})
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.scalar(select(Inventory).where(Inventory.id==r.inventory_id).with_for_update())
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity); inv.quantity=max(0,inv.quantity-r.quantity)
   r.status='consumed'
  ensure_invoice(db,order)
 else:
  pay.status='failed'; pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'failure'}
  order.payment_status='failed'; previous_status=order.status; order.status='payment_failed'
  append_order_status(db,order,user,'payment_failed',f'Simulation payment failed; status changed from {previous_status} to payment_failed',previous_status=previous_status)
  record_order_activity(db,order,'payment_failed',{'payment_mode':'simulation'})
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.scalar(select(Inventory).where(Inventory.id==r.inventory_id).with_for_update())
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity)
   r.status='released'
 db.commit(); db.refresh(order)
 if outcome=='success': notify_new_order(db, order, 'order_placed')
 return {'simulated':True,'order':order_dict(order,db),'message':'Simulation complete; no real payment was processed'}

@router.post('/payments/webhook')
async def razorpay_webhook(request:Request,db:Session=Depends(get_db),signature:str|None=Header(None,alias='X-Razorpay-Signature')):
 raw=await request.body()
 try: event=json.loads(raw)
 except Exception: raise HTTPException(400,'Invalid Razorpay webhook payload')
 event_type=str(event.get('event') or 'unknown')
 payload=event.get('payload') or {}
 pay=None
 if event_type in ('payment.captured','payment.failed'):
  p=((payload.get('payment') or {}).get('entity') or {})
  gateway_order=p.get('order_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
 elif event_type in ('refund.processed','refund.failed'):
  refund_payload=((payload.get('refund') or {}).get('entity') or {})
  gateway_payment=refund_payload.get('payment_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_payment_id==gateway_payment).with_for_update()) if gateway_payment else None
 else:
  return {'received':True,'ignored':True}
 if not pay:
  return {'received':True,'matched':False}
 order_for_signature=db.get(RetailOrder,pay.order_id)
 if not order_for_signature:
  return {'received':True,'matched':False}
 creds=menmozhi_credentials(db)
 if not creds['webhook_secret'] or not signature: raise HTTPException(400,'Retailer webhook signature is required')
 expected=hmac.new(creds['webhook_secret'].encode(),raw,hashlib.sha256).hexdigest()
 if not hmac.compare_digest(expected,signature): raise HTTPException(400,'Invalid retailer webhook signature')
 event_id,digest=event_identity(raw,request.headers.get('X-Razorpay-Event-Id'))
 ledger,duplicate=begin_webhook(db,'razorpay_storefront',event_id,event_type,digest)
 if duplicate: return {'received':True,'duplicate':True,'event_id':event_id}
 if event_type in ('payment.captured','payment.failed'):
  p=((payload.get('payment') or {}).get('entity') or {})
  gateway_order=p.get('order_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
  if not pay:
   finish_webhook(db,ledger,'ignored','No matching storefront payment')
   return {'received':True,'matched':False}
  order=db.scalar(select(RetailOrder).where(RetailOrder.id==pay.order_id).with_for_update())
  if not order:
   finish_webhook(db,ledger,'ignored','No matching order')
   return {'received':True,'matched':False}
  if event_type=='payment.captured':
   if int(p.get('amount',0))!=int(Decimal(str(pay.amount))*100) or p.get('currency')!=pay.currency:
    finish_webhook(db,ledger,'failed','Captured payment amount or currency does not match the order')
    raise HTTPException(409,'Captured payment amount or currency does not match the order')
   if pay.status not in ('captured','partially_refunded','refunded'):
    pay.status='captured'; pay.gateway_payment_id=p.get('id'); pay.raw_payload=event
    order.payment_status='paid'; previous_status=order.status; order.status='confirmed'
    append_order_status(db,order,None,'confirmed',f'Razorpay payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
    record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'razorpay_webhook'})
    for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
     inv=db.get(Inventory,reservation.inventory_id)
     if inv:
      inv.reserved_quantity=max(0,inv.reserved_quantity-reservation.quantity)
      inv.quantity=max(0,inv.quantity-reservation.quantity)
     reservation.status='consumed'
    ensure_invoice(db,order)
   db.commit()
   if order.payment_status in ('paid','partially_refunded','refunded'):
    notify_new_order(db,order,'order_placed')
  elif event_type=='payment.failed' and pay.status not in ('captured','partially_refunded','refunded','failed'):
   pay.status='failed'; pay.raw_payload=event; order.payment_status='failed'; previous_status=order.status; order.status='payment_failed'
   append_order_status(db,order,None,'payment_failed',f'Razorpay payment failed; status changed from {previous_status} to payment_failed',previous_status=previous_status)
   record_order_activity(db,order,'payment_failed',{'payment_mode':'razorpay_webhook'})
   for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
    inv=db.get(Inventory,reservation.inventory_id)
    if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-reservation.quantity)
    reservation.status='released'
   db.commit()
  finish_webhook(db,ledger,'processed')
  return {'received':True,'matched':True}
 if event_type in ('refund.processed','refund.failed'):
  refund_payload=((payload.get('refund') or {}).get('entity') or {})
  gateway_refund=refund_payload.get('id')
  gateway_payment=refund_payload.get('payment_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_payment_id==gateway_payment).with_for_update()) if gateway_payment else None
  refund=db.scalar(select(RetailRefund).where(RetailRefund.gateway_refund_id==gateway_refund).with_for_update()) if gateway_refund else None
  if not refund and pay and refund_payload.get('amount') is not None:
   refund_amount=(Decimal(str(refund_payload.get('amount')))/Decimal('100')).quantize(CENT)
   refund=db.scalar(select(RetailRefund).where(RetailRefund.payment_id==pay.id,RetailRefund.amount==refund_amount,RetailRefund.gateway_refund_id.is_(None)).order_by(RetailRefund.created_at.desc()).with_for_update())
  if not pay or not refund:
   finish_webhook(db,ledger,'failed','Matching local refund record is not available yet')
   raise HTTPException(503,'Refund record is not available yet; retry the webhook')
  order=db.get(RetailOrder,pay.order_id)
  if not order:
   finish_webhook(db,ledger,'ignored','No matching order for refund')
   return {'received':True,'matched':False}
  refund.gateway_refund_id=refund.gateway_refund_id or gateway_refund
  refund.status='processed' if event_type=='refund.processed' else 'failed'
  refund.processed_at=datetime.now(timezone.utc) if refund.status=='processed' else None
  db.flush()
  processed_total=db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(
   RetailRefund.payment_id==pay.id,RetailRefund.status=='processed'
  )) or Decimal('0')
  previous_payment_status=order.payment_status
  if processed_total>=Decimal(str(pay.amount)):
   pay.status='refunded'
   order.payment_status='refunded'
  elif processed_total>0:
   pay.status='partially_refunded'
   order.payment_status='partially_refunded'
  elif event_type=='refund.failed':
   pay.status='captured'
   order.payment_status='paid'
  append_order_status(
   db,order,None,'refund_'+refund.status,
   f'Razorpay refund event {event_type}; refund {refund.id} is {refund.status}.',
   previous_status='payment_'+previous_payment_status,
  )
  db.commit()
  finish_webhook(db,ledger,'processed')
  return {'received':True,'matched':True,'refund_status':refund.status}
 finish_webhook(db,ledger,'ignored')
 return {'received':True,'ignored':True,'event':event_type}

def notification_access(user:User=Depends(current_user),db:Session=Depends(get_db)):
 if user.role.code in ('admin','super_admin','end_user','manager','staff') or has_permission(db,user,'orders.view'):
  return user
 raise HTTPException(403,'Missing permission: orders.view')

@router.get('/admin/notifications/events')
def notification_events(user:User=Depends(notification_access),db:Session=Depends(get_db)):
 if user.role.code=='super_admin':
  topic='retail:notifications'
 else:
  tenant=tenant_for_user(db,user)
  topic=f'retail:notifications:{tenant.id}'
 initial={'connected':True,'user_id':user.id}
 db.close()
 return StreamingResponse(redis_event_stream(topic,initial),media_type='text/event-stream',
  headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no','Connection':'keep-alive'})

@router.get('/admin/notifications')
def admin_notifications(unread_only:bool=False,limit:int=50,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 q=select(OrderNotification).join(RetailOrder,RetailOrder.id==OrderNotification.order_id)
 filters=order_scope_filters(db,user)
 if filters:
  q=q.where(*filters)
 if unread_only: q=q.where(OrderNotification.is_read.is_(False))
 rows=db.scalars(q.order_by(OrderNotification.created_at.desc()).limit(min(max(limit,1),100))).all()
 unread_query=select(func.count(OrderNotification.id)).join(RetailOrder,RetailOrder.id==OrderNotification.order_id).where(OrderNotification.is_read.is_(False))
 if filters:
  unread_query=unread_query.where(*filters)
 unread=db.scalar(unread_query) or 0
 return {'items':[{'id':n.id,'order_id':n.order_id,'event':n.event,'title':n.title,'message':n.message,'details':n.details,'is_read':n.is_read,'email_status':n.email_status,'whatsapp_status':n.whatsapp_status,'created_at':n.created_at} for n in rows],'unread_count':unread}

@router.patch('/admin/notifications/{notification_id}/read')
def mark_notification_read(notification_id:str,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 n=db.scalar(select(OrderNotification).join(RetailOrder,RetailOrder.id==OrderNotification.order_id).where(
  OrderNotification.id==notification_id,*order_scope_filters(db,user)
 ))
 if not n: raise HTTPException(404,'Notification not found')
 n.is_read=True; db.commit()
 return {'id':n.id,'is_read':True}

@router.post('/admin/notifications/read-all')
def mark_all_notifications_read(user:User=Depends(notification_access),db:Session=Depends(get_db)):
 scoped_order_ids=select(RetailOrder.id).where(*order_scope_filters(db,user))
 db.query(OrderNotification).filter(
  OrderNotification.is_read.is_(False),
  OrderNotification.order_id.in_(scoped_order_ids),
 ).update({OrderNotification.is_read:True},synchronize_session=False)
 db.commit(); return {'ok':True}

@router.get('/orders')
def my_orders(user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 rows=db.scalars(select(RetailOrder).where(RetailOrder.user_id==user.id).order_by(RetailOrder.created_at.desc())).all(); return [order_dict(x,db) for x in rows]
@router.get('/orders/{order_id}')
def my_order(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not o: raise HTTPException(404,'Order not found')
 return order_dict(o,db)

@router.get('/orders/{order_id}/invoice')
def download_invoice(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not order or order.payment_status not in ('paid','refunded'): raise HTTPException(404,'Invoice is not available')
 invoice=db.scalar(select(RetailInvoice).where(RetailInvoice.order_id==order.id))
 if not invoice: invoice=ensure_invoice(db,order); db.commit()
 path=Path(invoice.file_path)
 if not path.exists(): raise HTTPException(404,'Invoice file is missing')
 return FileResponse(path,media_type='application/pdf',filename=f'{invoice.invoice_number}.pdf')

def require_order_management(db,user):
 if user.role.code in ('admin','super_admin'):
  return
 if not has_permission(db,user,'orders.manage'):
  raise HTTPException(403,'Missing permission: orders.manage')


def order_scope_filters(db,user):
 if not hasattr(user,"tenant_id"):
  return legacy_order_scope_filters(db,user)
 if user.role.code=='super_admin':
  return []
 tenant=tenant_for_user(db,user)
 owner_id=tenant.owner_user_id
 tenant_id=tenant.id
 buyer_account=aliased(User)
 buyer_matches=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(buyer_account.tenant_id==tenant_id,buyer_account.retailer_id==owner_id,buyer_account.parent_user_id==owner_id),
 ))
 buyer_conflicts=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(
   and_(buyer_account.tenant_id.is_not(None),buyer_account.tenant_id!=tenant_id),
   and_(buyer_account.retailer_id.is_not(None),buyer_account.retailer_id!=owner_id),
   and_(buyer_account.tenant_id.is_(None),buyer_account.retailer_id.is_(None),
        buyer_account.parent_user_id.is_not(None),buyer_account.parent_user_id!=owner_id),
  ),
 ))
 product_matches=exists(
  select(RetailOrderItem.id).join(Product,Product.id==RetailOrderItem.product_id).where(
   RetailOrderItem.order_id==RetailOrder.id,
   or_(Product.tenant_id==tenant_id,Product.retailer_id==owner_id),
  )
 )
 product_conflicts=exists(
  select(RetailOrderItem.id).join(Product,Product.id==RetailOrderItem.product_id).where(
   RetailOrderItem.order_id==RetailOrder.id,
   or_(
    and_(Product.tenant_id.is_not(None),Product.tenant_id!=tenant_id),
    and_(Product.tenant_id.is_(None),Product.retailer_id.is_not(None),Product.retailer_id!=owner_id),
   ),
  )
 )
 branch_matches=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,
  or_(Branch.tenant_id==tenant_id,Branch.retailer_id==owner_id),
 ))
 branch_conflicts=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,
  or_(
   and_(Branch.tenant_id.is_not(None),Branch.tenant_id!=tenant_id),
   and_(Branch.tenant_id.is_(None),Branch.retailer_id.is_not(None),Branch.retailer_id!=owner_id),
  ),
 ))
 reservation_matches=exists(
  select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id).where(
   OrderInventoryReservation.order_id==RetailOrder.id,
   or_(Branch.tenant_id==tenant_id,Branch.retailer_id==owner_id),
  )
 )
 reservation_conflicts=exists(
  select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id).where(
   OrderInventoryReservation.order_id==RetailOrder.id,
   or_(
    and_(Branch.tenant_id.is_not(None),Branch.tenant_id!=tenant_id),
    and_(Branch.tenant_id.is_(None),Branch.retailer_id.is_not(None),Branch.retailer_id!=owner_id),
   ),
  )
 )
 legacy_owned=and_(
  RetailOrder.tenant_id.is_(None),
  RetailOrder.retailer_id.is_(None),
  ~buyer_conflicts,~product_conflicts,~branch_conflicts,~reservation_conflicts,
  or_(buyer_matches,product_matches,branch_matches,reservation_matches),
 )
 filters=[or_(RetailOrder.tenant_id==tenant_id,and_(RetailOrder.tenant_id.is_(None),RetailOrder.retailer_id==owner_id),legacy_owned)]
 if user.role.code not in ('admin','super_admin'):
  branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==user.id)).all())
  if branch_ids:
   filters.append(or_(RetailOrder.branch_id.is_(None),RetailOrder.branch_id.in_(branch_ids)))
 return filters


def order_is_in_scope(db,user,order_id):
 return bool(db.scalar(select(RetailOrder.id).where(
  RetailOrder.id==order_id,*order_scope_filters(db,user)
 ).limit(1)))


def build_admin_order_query(db,user,status=None,payment_status=None,payment_method=None,date_from=None,date_to=None,search=None):
 q=select(RetailOrder,User).outerjoin(User,User.id==RetailOrder.user_id).where(*order_scope_filters(db,user))
 if status: q=q.where(RetailOrder.status==status)
 if payment_status: q=q.where(RetailOrder.payment_status==payment_status)
 if payment_method: q=q.where(RetailOrder.payment_method==payment_method)
 if date_from:
  start=datetime.combine(date_from,datetime.min.time(),tzinfo=timezone.utc)
  q=q.where(RetailOrder.created_at>=start)
 if date_to:
  end=datetime.combine(date_to+timedelta(days=1),datetime.min.time(),tzinfo=timezone.utc)
  q=q.where(RetailOrder.created_at<end)
 if search and search.strip():
  needle='%'+search.strip()+'%'
  q=q.where(or_(RetailOrder.order_number.ilike(needle),User.full_name.ilike(needle),User.email.ilike(needle),RetailOrder.guest_name.ilike(needle),RetailOrder.guest_email.ilike(needle),RetailOrder.guest_phone.ilike(needle)))
 return q


@router.get('/admin/orders')
def admin_orders(status:str|None=None,payment_status:str|None=None,payment_method:str|None=None,
 date_from:date|None=None,date_to:date|None=None,search:str|None=None,
 page:int=1,page_size:int=20,user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=build_admin_order_query(db,user,status,payment_status,payment_method,date_from,date_to,search)
 total=db.scalar(select(func.count()).select_from(q.subquery())) or 0
 rows=db.execute(q.order_by(RetailOrder.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[order_dict(order,db) for order,customer in rows],'total':total,'page':page,'page_size':page_size,'pages':(total+page_size-1)//page_size}


def make_orders_xlsx(headers,rows):
 def column_name(number):
  result=''
  while number:
   number,remainder=divmod(number-1,26)
   result=chr(65+remainder)+result
  return result
 def cell_xml(reference,value):
  if value is None: return f'<c r="{reference}"/>'
  if isinstance(value,(int,float,Decimal)) and not isinstance(value,bool):
   return f'<c r="{reference}"><v>{value}</v></c>'
  return f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'
 all_rows=[headers]+rows
 xml_rows=[]
 for row_number,row in enumerate(all_rows,1):
  cells=''.join(cell_xml(f'{column_name(index)}{row_number}',value) for index,value in enumerate(row,1))
  xml_rows.append(f'<row r="{row_number}">{cells}</row>')
 last_cell=f'{column_name(len(headers))}{max(1,len(all_rows))}'
 worksheet=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
  '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
  '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
  f'<dimension ref="A1:{last_cell}"/><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
 output=BytesIO()
 with ZipFile(output,'w',ZIP_DEFLATED) as workbook:
  workbook.writestr('[Content_Types].xml','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>''')
  workbook.writestr('_rels/.rels','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>''')
  workbook.writestr('xl/workbook.xml','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>''')
  workbook.writestr('xl/_rels/workbook.xml.rels','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>''')
  workbook.writestr('xl/worksheets/sheet1.xml',worksheet)
 return output.getvalue()


@router.get('/admin/orders/export')
def export_admin_orders(status:str|None=None,payment_status:str|None=None,payment_method:str|None=None,
 date_from:date|None=None,date_to:date|None=None,search:str|None=None,
 user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 q=build_admin_order_query(db,user,status,payment_status,payment_method,date_from,date_to,search)
 records=db.execute(q.order_by(RetailOrder.created_at.desc())).all()
 rows=[]
 for order,customer in records:
  items=db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id==order.id)).all()
  item_summary='; '.join(f'{item.product_name} ({item.sku}) × {item.quantity}' for item in items)
  address=order.address_snapshot or {}
  delivery=', '.join(str(address.get(key) or '') for key in ('line1','line2','city','state','pincode','country')).strip(', ')
  created=order.created_at.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC') if order.created_at else ''
  rows.append([
   order.order_number,created,customer.full_name if customer else (order.guest_name or address.get('recipient_name','Guest')),customer.email if customer else (order.guest_email or ''),address.get('phone') or (order.guest_phone or ''),
   item_summary,sum(int(item.quantity or 0) for item in items),order.subtotal,order.discount,
   order.tax_amount,order.shipping_amount,order.total,order.currency,order.payment_method,
   order.payment_status,order.status,order.retailer_id or '',order.branch_id or '',delivery,order.notes or '',
   order.buyer_gstin or '',order.buyer_gst_name or '',bool(order.buyer_gst_requested)
  ])
 headers=[
  'Order number','Created at (UTC)','Customer','Email','Phone','Items','Units',
  'Subtotal','Discount','Tax','Shipping','Total','Currency','Payment method',
  'Payment status','Fulfilment status','Retailer ID','Branch ID','Delivery address',
  'Customer instructions','Buyer GSTIN','GST billing name','GST invoice requested'
 ]
 data=make_orders_xlsx(headers,rows)
 stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
 return StreamingResponse(
  BytesIO(data),
  media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  headers={'Content-Disposition':f'attachment; filename="retail-orders-{stamp}.xlsx"'}
)


@router.patch('/admin/orders/{order_id}')
def update_order(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id):
  raise HTTPException(404,'Order not found')
 new=data.get('status')
 allowed={'processing','packed','ready_for_pickup','shipped','in_transit','delivered','collected','cancelled','returned'}
 if new not in allowed: raise HTTPException(400,'Invalid order status')
 if new=='returned' and o.status not in ('delivered','collected','shipped','in_transit'):
  raise HTTPException(409,'Only shipped, delivered or collected orders can be marked returned')
 if new=='cancelled' and o.status in ('delivered','collected','returned'):
  raise HTTPException(409,'Delivered or returned orders must use the return workflow')
 if new=='cancelled' and o.payment_status in ('pending','failed'):
  for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==o.id,OrderInventoryReservation.status=='reserved')).all():
   inventory=db.get(Inventory,reservation.inventory_id)
   if inventory: inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity)
   reservation.status='released'
 previous=o.status
 o.status=new
 refund_due=o.payment_status in ('paid','partially_refunded') and new in ('cancelled','returned')
 note=f'Fulfilment status changed from {previous} to {new}. {str(data.get("note") or "").strip()}'
 if refund_due: note+=' Payment was collected; record the customer refund from the order refund action.'
 append_order_status(db,o,user,new,note,previous_status=previous)
 db.commit()
 return order_dict(o,db)


@router.patch('/admin/orders/{order_id}/payment')
def settle_cod_payment(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 if o.payment_method!='cod' or o.payment_status!='pending': raise HTTPException(409,'Only unpaid Cash on Delivery orders can be marked paid here')
 if data.get('payment_status')!='paid': raise HTTPException(400,'Set payment_status to paid after confirming receipt')
 note=str(data.get('note') or '').strip()
 reference=str(data.get('reference') or '').strip()
 if len(note)>500 or len(reference)>120: raise HTTPException(400,'Payment note or reference is too long')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==o.id).with_for_update())
 if not pay:
  pay=RetailPayment(order_id=o.id,gateway='manual_cod',amount=o.total,currency=o.currency or 'INR',
   status='captured',raw_payload={'recorded_by':user.id,'payment_method':'cod','payment_reference':reference or None})
  db.add(pay)
 else:
  pay.status='captured'
  pay.raw_payload={**(pay.raw_payload or {}),'recorded_by':user.id,'payment_method':'cod','payment_reference':reference or None}
 previous_order_status=o.status
 o.payment_status='paid'
 if o.status=='pending_payment': o.status='confirmed'
 for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==o.id,OrderInventoryReservation.status=='reserved')).all():
  inventory=db.get(Inventory,reservation.inventory_id)
  if inventory:
   inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity)
   inventory.quantity=max(0,inventory.quantity-reservation.quantity)
  reservation.status='consumed'
 ensure_invoice(db,o)
 payment_note=f"Payment marked paid by {user.full_name} ({user.email}) via COD."
 if reference: payment_note+=f" Reference: {reference}."
 if note: payment_note+=f" Note: {note}"
 db.add(RetailOrderStatusEvent(order_id=o.id,actor_user_id=user.id,previous_status='payment_pending',new_status='payment_paid',note=payment_note))
 if o.status!=previous_order_status:
  append_order_status(db,o,user,o.status,'Order confirmed after COD collection was marked paid.',previous_status=previous_order_status)
 record_order_activity(db,o,'purchase_succeeded',{'payment_mode':'cod','manually_marked_paid':True,'payment_reference':reference or None})
 db.commit()
 return order_dict(o,db)


@router.post('/admin/orders/{order_id}/refund')
def refund_order(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 if o.payment_status not in ('paid','partially_refunded'):
  raise HTTPException(409,'Only orders with collected payment can be refunded')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==o.id).with_for_update())
 if not pay and o.payment_method!='razorpay':
  pay=RetailPayment(order_id=o.id,gateway='manual_legacy',amount=o.total,currency=o.currency or 'INR',status='captured',raw_payload={'legacy_manual_payment':True})
  db.add(pay); db.flush()
 if not pay or pay.status not in ('captured','partially_refunded'):
  raise HTTPException(409,'A captured payment record is not available for this order')
 amount=money(data.get('amount',o.total))
 reason=str(data.get('reason') or '').strip()
 method=str(data.get('refund_method') or ('gateway' if pay.gateway=='razorpay' else 'manual')).lower()
 reference=str(data.get('reference') or '').strip()
 if not reason or len(reason)>1000: raise HTTPException(400,'Enter a refund reason up to 1,000 characters')
 if amount<=0: raise HTTPException(400,'Refund amount must be greater than zero')
 if method not in ('gateway','manual'): raise HTTPException(400,'Refund method must be gateway or manual')
 if method=='manual' and not reference: raise HTTPException(400,'Enter the bank/UPI refund reference after completing the manual refund')
 if len(reference)>120: raise HTTPException(400,'Refund reference must be 120 characters or fewer')
 if method=='gateway' and (pay.gateway!='razorpay' or not pay.gateway_payment_id):
  raise HTTPException(409,'Gateway refunds are available only for captured Razorpay payments. Choose manual refund for COD or offline payments.')
 already=db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(RetailRefund.payment_id==pay.id,RetailRefund.status.notin_(['failed','cancelled']))) or Decimal('0.00')
 remaining=money(pay.amount)-money(already)
 if amount>remaining: raise HTTPException(409,f'Refund amount exceeds the remaining refundable balance of INR {remaining:.2f}')
 gateway_refund_id=None
 refund_status='processed' if method=='manual' else 'requested'
 processed_at=datetime.now(timezone.utc) if method=='manual' else None
 if method=='gateway':
  creds=menmozhi_credentials(db)
  try:
   response=requests.post(f"{creds['api_base_url']}/v1/payments/{pay.gateway_payment_id}/refund",
    auth=(creds['key_id'],creds['key_secret']),
    json={'amount':int(amount*100),'notes':{'reason':reason,'order_number':o.order_number}},timeout=20)
   response.raise_for_status()
   gateway_result=response.json()
   gateway_refund_id=gateway_result.get('id')
   raw_status=str(gateway_result.get('status') or 'pending').lower()
   refund_status='processed' if raw_status=='processed' else ('failed' if raw_status=='failed' else 'requested')
   processed_at=datetime.now(timezone.utc) if refund_status=='processed' else None
  except Exception: raise HTTPException(502,'Unable to create refund with payment gateway')
 refund=RetailRefund(payment_id=pay.id,gateway_refund_id=gateway_refund_id,amount=amount,status=refund_status,reason=reason,
  refund_method=method,reference=reference or None,actor_user_id=user.id,processed_at=processed_at)
 db.add(refund); db.flush()
 processed_total=money(db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(RetailRefund.payment_id==pay.id,RetailRefund.status=='processed')) or Decimal('0.00'))
 previous_payment_status=o.payment_status
 if processed_total>=money(pay.amount):
  pay.status='refunded'; o.payment_status='refunded'
 elif processed_total>0:
  pay.status='partially_refunded'; o.payment_status='partially_refunded'
 note=f'{method.title()} refund {amount:.2f} {refund_status} by {user.full_name} ({user.email}). Reason: {reason}.'
 if reference: note+=f' Reference: {reference}.'
 if gateway_refund_id: note+=f' Gateway refund ID: {gateway_refund_id}.'
 append_order_status(db,o,user,'refund_'+refund_status,note,previous_status='payment_'+previous_payment_status)
 record_order_activity(db,o,'refund_processed' if refund_status=='processed' else 'refund_requested',{
  'refund_id':refund.id,'refund_method':method,'refund_amount':str(amount),'refund_status':refund_status,
  'refund_reference':reference or None,'gateway_refund_id':gateway_refund_id,'actor_user_id':user.id})
 db.commit()
 return {'refund_id':refund.id,'gateway_refund_id':gateway_refund_id,'status':refund_status,
  'refund_method':method,'reference':reference or None,'amount':str(amount),
  'payment_status':o.payment_status,'refundable_balance':str(max(Decimal('0.00'),remaining-amount))}



@router.get('/orders/{order_id}/history')
def customer_order_history(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not order: raise HTTPException(404,'Order not found')
 rows=db.scalars(select(RetailOrderStatusEvent).where(RetailOrderStatusEvent.order_id==order.id).order_by(RetailOrderStatusEvent.created_at)).all()
 return {'order_id':order.id,'order_number':order.order_number,'current_status':order.status,'events':[{'id':x.id,'previous_status':x.previous_status,'status':x.new_status,'note':x.note,'created_at':x.created_at} for x in rows]}


@router.get('/admin/orders/{order_id}/history')
def admin_order_history(order_id:str,user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 order=db.get(RetailOrder,order_id)
 if not order or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 rows=db.execute(select(RetailOrderStatusEvent,User).outerjoin(User,User.id==RetailOrderStatusEvent.actor_user_id).where(RetailOrderStatusEvent.order_id==order.id).order_by(RetailOrderStatusEvent.created_at)).all()
 return {'order_id':order.id,'order_number':order.order_number,'current_status':order.status,'events':[{'id':e.id,'previous_status':e.previous_status,'status':e.new_status,'note':e.note,'actor_name':actor.full_name if actor else 'System','actor_email':actor.email if actor else None,'created_at':e.created_at} for e,actor in rows]}


@router.get('/activity')
def my_commerce_activity(page:int=1,page_size:int=30,event_type:str|None=None,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=select(CommerceActivityEvent).where(CommerceActivityEvent.user_id==user.id)
 if event_type=='wishlist': q=q.where(CommerceActivityEvent.event_type.like('wishlist_%'))
 elif event_type=='cart': q=q.where(CommerceActivityEvent.event_type.like('cart_%'))
 elif event_type: q=q.where(CommerceActivityEvent.event_type==event_type)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.scalars(q.order_by(CommerceActivityEvent.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[{'id':x.id,'event_type':x.event_type,'product_id':x.product_id,'variant_id':x.variant_id,'product_name':x.product_name,'sku':x.sku,'variant_name':x.variant_name,'quantity':x.quantity,'unit_price':str(x.unit_price) if x.unit_price is not None else None,'currency':x.currency,'created_at':x.created_at} for x in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}


@router.get('/admin/activity')
def admin_commerce_activity(page:int=1,page_size:int=30,event_type:str|None=None,query:str|None=None,
                            start_date:str|None=None,end_date:str|None=None,
                            user:User=Depends(notification_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 base=select(CommerceActivityEvent,User).join(User,User.id==CommerceActivityEvent.user_id)
 filters=[]
 if start_date:
  try: filters.append(CommerceActivityEvent.created_at>=datetime.strptime(start_date,'%Y-%m-%d').replace(tzinfo=timezone.utc))
  except ValueError: raise HTTPException(400,'Start date must use YYYY-MM-DD')
 if end_date:
  try: filters.append(CommerceActivityEvent.created_at<datetime.strptime(end_date,'%Y-%m-%d').replace(tzinfo=timezone.utc)+timedelta(days=1))
  except ValueError: raise HTTPException(400,'End date must use YYYY-MM-DD')
 if query:
  term=f'%{query.strip()}%'
  filters.append((User.full_name.ilike(term))|(User.email.ilike(term))|(User.phone.ilike(term))|(CommerceActivityEvent.product_name.ilike(term))|(CommerceActivityEvent.sku.ilike(term)))
 summary_rows=db.execute(select(CommerceActivityEvent.event_type,func.count()).join(User,User.id==CommerceActivityEvent.user_id).where(*filters).group_by(CommerceActivityEvent.event_type)).all()
 counts={kind:int(count) for kind,count in summary_rows}
 unique_customers=int(db.scalar(select(func.count(func.distinct(CommerceActivityEvent.user_id))).join(User,User.id==CommerceActivityEvent.user_id).where(*filters)) or 0)
 summary={
  'total_events':sum(counts.values()),'unique_customers':unique_customers,
  'tryon_clicks':counts.get('tryon_clicked',0),'wishlist_adds':counts.get('wishlist_added',0),
  'cart_adds':counts.get('cart_added',0),'checkout_started':counts.get('checkout_started',0),
  'cod_opted':counts.get('cod_opted',0),'payment_failures':counts.get('payment_failed',0),
  'payment_abandoned':counts.get('payment_abandoned',0),'purchases_succeeded':counts.get('purchase_succeeded',0),
 }
 q=base.where(*filters) if filters else base
 if event_type=='wishlist': q=q.where(CommerceActivityEvent.event_type.like('wishlist_%'))
 elif event_type=='cart': q=q.where(CommerceActivityEvent.event_type.like('cart_%'))
 elif event_type: q=q.where(CommerceActivityEvent.event_type==event_type)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.execute(q.order_by(CommerceActivityEvent.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {
  'items':[{'id':e.id,'event_type':e.event_type,'product_id':e.product_id,'variant_id':e.variant_id,
   'product_name':e.product_name,'sku':e.sku,'variant_name':e.variant_name,'quantity':e.quantity,
   'unit_price':str(e.unit_price) if e.unit_price is not None else None,'currency':e.currency,
   'extra_data':e.extra_data or {},'created_at':e.created_at,'user_id':shopper.id,
   'user_name':shopper.full_name,'user_email':shopper.email,'user_phone':shopper.phone,
   'user_role':shopper.role.code} for e,shopper in rows],
  'summary':summary,'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size
 }


def _issue_dict(issue,user,include_internal=False):
 return {'id':issue.id,'issue_number':issue.issue_number,'subject':issue.subject,'category':issue.category,'description':issue.description,'status':issue.status,'priority':issue.priority,'order_id':issue.order_id,'assigned_to_user_id':issue.assigned_to_user_id,'resolution_note':issue.resolution_note,'created_at':issue.created_at,'updated_at':issue.updated_at,'resolved_at':issue.resolved_at,'customer':{'id':user.id,'name':user.full_name,'email':user.email,'phone':user.phone} if user else None}


@router.get('/issues')
def customer_issues(user:User=Depends(current_user),db:Session=Depends(get_db)):
 rows=db.scalars(select(CustomerIssue).where(CustomerIssue.user_id==user.id).order_by(CustomerIssue.created_at.desc())).all()
 return [_issue_dict(x,user) for x in rows]


@router.post('/issues')
def create_customer_issue(data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 subject=str(data.get('subject','')).strip()
 description=str(data.get('description','')).strip()
 category=str(data.get('category','general')).strip().lower()
 allowed_categories={'order','delivery','payment','product','return_refund','tryon','technical','general'}
 if len(subject)<4 or len(subject)>180: raise HTTPException(400,'Issue subject must be between 4 and 180 characters')
 if len(description)<10 or len(description)>5000: raise HTTPException(400,'Issue description must be between 10 and 5000 characters')
 if category not in allowed_categories: raise HTTPException(400,'Choose a valid issue category')
 order_id=data.get('order_id')
 if order_id:
  order_query=select(RetailOrder.id).where(RetailOrder.id==order_id)
  if user.role.code=='customer': order_query=order_query.where(RetailOrder.user_id==user.id)
  if not db.scalar(order_query): raise HTTPException(404,'The selected order was not found')
 issue=CustomerIssue(issue_number='ISS-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+uuid4().hex[:7].upper(),
  user_id=user.id,order_id=order_id,subject=subject,category=category,description=description,status='open',priority='normal')
 db.add(issue); db.flush()
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=description,is_internal=False))
 db.commit()
 return _issue_dict(issue,user)


@router.get('/issues/{issue_id}')
def customer_issue_detail(issue_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
 issue=db.scalar(select(CustomerIssue).where(CustomerIssue.id==issue_id,CustomerIssue.user_id==user.id))
 if not issue: raise HTTPException(404,'Issue not found')
 messages_query=select(CustomerIssueMessage).where(CustomerIssueMessage.issue_id==issue.id)
 if user.role.code not in ('admin','super_admin'): messages_query=messages_query.where(CustomerIssueMessage.is_internal.is_(False))
 messages=db.scalars(messages_query.order_by(CustomerIssueMessage.created_at)).all()
 return {**_issue_dict(issue,user),'messages':[{'id':m.id,'message':m.message,'sender':'You' if m.sender_user_id==user.id else 'Support','created_at':m.created_at} for m in messages]}


@router.post('/issues/{issue_id}/messages')
def customer_issue_message(issue_id:str,data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 issue=db.scalar(select(CustomerIssue).where(CustomerIssue.id==issue_id,CustomerIssue.user_id==user.id).with_for_update())
 if not issue: raise HTTPException(404,'Issue not found')
 if user.role.code not in ('admin','super_admin') and issue.status in ('resolved','closed'): raise HTTPException(409,'This issue is closed. Open a new issue for further help.')
 message=str(data.get('message','')).strip()
 if len(message)<2 or len(message)>5000: raise HTTPException(400,'Message must be between 2 and 5000 characters')
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=message,is_internal=False))
 issue.status='open' if issue.status=='waiting_customer' else issue.status
 issue.updated_at=datetime.now(timezone.utc)
 db.commit()
 return {'sent':True,'issue_id':issue.id}


@router.get('/admin/issues')
def admin_issues(status:str|None=None,priority:str|None=None,page:int=1,page_size:int=25,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=select(CustomerIssue,User).join(User,User.id==CustomerIssue.user_id)
 if status: q=q.where(CustomerIssue.status==status)
 if priority: q=q.where(CustomerIssue.priority==priority)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.execute(q.order_by(CustomerIssue.updated_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[{**_issue_dict(issue,shopper),'customer':{'id':shopper.id,'name':shopper.full_name,'email':shopper.email,'phone':shopper.phone}} for issue,shopper in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}


@router.get('/admin/issues/{issue_id}')
def admin_issue_detail(issue_id:str,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 result=db.execute(select(CustomerIssue,User).join(User,User.id==CustomerIssue.user_id).where(CustomerIssue.id==issue_id)).first()
 if not result: raise HTTPException(404,'Issue not found')
 issue,shopper=result
 messages=db.execute(select(CustomerIssueMessage,User).outerjoin(User,User.id==CustomerIssueMessage.sender_user_id).where(CustomerIssueMessage.issue_id==issue.id).order_by(CustomerIssueMessage.created_at)).all()
 return {**_issue_dict(issue,shopper),'messages':[{'id':m.id,'message':m.message,'sender_name':sender.full_name if sender else 'System','sender_role':sender.role.code if sender else 'system','is_internal':m.is_internal,'created_at':m.created_at} for m,sender in messages]}


@router.post('/admin/issues/{issue_id}/messages')
def admin_issue_message(issue_id:str,data:dict,internal:bool=False,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 issue=db.get(CustomerIssue,issue_id)
 if not issue: raise HTTPException(404,'Issue not found')
 message=str(data.get('message','')).strip()
 if len(message)<2 or len(message)>5000: raise HTTPException(400,'Message must be between 2 and 5000 characters')
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=message,is_internal=bool(internal)))
 issue.updated_at=datetime.now(timezone.utc)
 db.commit()
 return {'sent':True,'issue_id':issue.id,'internal':bool(internal)}


@router.patch('/admin/issues/{issue_id}')
def update_customer_issue(issue_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 issue=db.get(CustomerIssue,issue_id)
 if not issue: raise HTTPException(404,'Issue not found')
 allowed_status={'open','in_progress','waiting_customer','resolved','closed'}
 allowed_priority={'low','normal','high','urgent'}
 previous=issue.status
 new_status=data.get('status',issue.status)
 priority=data.get('priority',issue.priority)
 if new_status not in allowed_status: raise HTTPException(400,'Invalid issue status')
 if priority not in allowed_priority: raise HTTPException(400,'Invalid issue priority')
 issue.status=new_status; issue.priority=priority
 if 'assigned_to_user_id' in data:
  assigned=data.get('assigned_to_user_id')
  if assigned and not db.get(User,assigned): raise HTTPException(404,'Assigned user not found')
  issue.assigned_to_user_id=assigned
 if 'resolution_note' in data: issue.resolution_note=str(data.get('resolution_note') or '')[:5000] or None
 if new_status in ('resolved','closed'):
  issue.resolved_at=issue.resolved_at or datetime.now(timezone.utc)
 else: issue.resolved_at=None
 issue.updated_at=datetime.now(timezone.utc)
 note=str(data.get('message','')).strip()
 if note:
  if len(note)>5000: raise HTTPException(400,'Issue note is too long')
  db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=note,is_internal=bool(data.get('internal',False))))
 elif new_status!=previous:
  db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=f'Status updated from {previous} to {new_status}.',is_internal=False))
 db.commit()
 return {'updated':True,'issue_id':issue.id,'previous_status':previous,'status':issue.status}

 if buyer_gst_requested:
  if not buyer_gstin or not re.fullmatch(gstin_pattern,buyer_gstin):
   raise HTTPException(400,'Enter a valid 15-character GSTIN or turn off GST invoice details.')
  if not buyer_gst_name or len(buyer_gst_name)>160:
   raise HTTPException(400,'Enter the registered billing name for the GST invoice.')
 else:
  buyer_gstin=None
  buyer_gst_name=None
 address_id=data.get('address_id'); a=db.scalar(select(CustomerAddress).where(CustomerAddress.id==address_id,CustomerAddress.user_id==user.id))
 if not a: raise HTTPException(400,'Select a valid delivery address')
 cart=db.scalars(select(ShoppingCartItem).where(ShoppingCartItem.user_id==user.id)).all()
 if not cart: raise HTTPException(400,'Your cart is empty')
 cart_products={ci.product_id:db.get(Product,ci.product_id) for ci in cart}
 if any(not p or p.is_archived for p in cart_products.values()): raise HTTPException(409,'A cart product is no longer available')
 seller_id=resolve_checkout_retailer_id(
  db,user,(product.retailer_id for product in cart_products.values() if product)
 )
 db.flush(); subtotal=Decimal('0.00'); tax_total=Decimal('0.00'); lines=[]; preferred_branch_id=data.get('branch_id')
 if preferred_branch_id and not db.scalar(select(Branch.id).where(Branch.id==preferred_branch_id,Branch.is_active.is_(True))):
  raise HTTPException(400,'Select an active delivery branch')
 for ci in cart:
  p=db.scalar(select(Product).where(Product.id==ci.product_id,Product.is_published.is_(True),Product.status=='approved',Product.is_archived.is_(False)).with_for_update())
  v=db.get(ProductVariant,ci.variant_id) if ci.variant_id else None
  if not p or (ci.variant_id and (not v or not v.is_active)): raise HTTPException(409,'A cart product or variant is no longer available')
  if seller_id and p.retailer_id not in (seller_id,None): raise HTTPException(409,'Cart products must belong to one retailer')
  if method=='cod' and not cod_is_available(commerce,p): raise HTTPException(400,f'Cash on Delivery is not available for {p.name}')
  price=money(v.selling_price if v and v.selling_price is not None else (p.discount_price or p.selling_price))
  try:
   allocations=allocate_inventory_across_branches(db,p.id,ci.variant_id,ci.quantity,preferred_branch_id)
  except HTTPException as exc:
   if exc.status_code==409:
    raise HTTPException(409,f'Insufficient stock for {p.name} across available branches; update the quantity or remove this item')
   raise
  line=price*ci.quantity; tax=(line*Decimal(str(p.tax_rate))/Decimal('100')).quantize(CENT)
  subtotal+=line; tax_total+=tax; lines.append((ci,p,v,allocations,price,tax,line))
 fulfilment_branch_ids={inv.branch_id for ci,p,v,allocations,price,tax,line in lines for inv,allocated_qty in allocations if inv.branch_id}
 has_unassigned_inventory=any(inv.branch_id is None for ci,p,v,allocations,price,tax,line in lines for inv,allocated_qty in allocations)
 order_branch_id=next(iter(fulfilment_branch_ids)) if len(fulfilment_branch_ids)==1 and not has_unassigned_inventory else None
 ship=money(commerce.get('shipping_fee',settings.DEFAULT_SHIPPING_FEE)); discount=Decimal('0.00'); total=subtotal-discount+tax_total+ship
 order=RetailOrder(order_number='MMZ-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+uuid4().hex[:8].upper(),user_id=user.id,retailer_id=seller_id,tenant_id=seller_id,branch_id=order_branch_id,status='pending_payment' if method=='razorpay' else 'confirmed',payment_status='pending',payment_method=method,address_snapshot={k:getattr(a,k) for k in ['recipient_name','phone','line1','line2','city','state','pincode','country']},subtotal=subtotal,discount=discount,tax_amount=tax_total,shipping_amount=ship,total=total,currency='INR',idempotency_key=idempotency_key,notes=notes)
 db.add(order); db.flush()
 db.add(RetailOrderStatusEvent(order_id=order.id,actor_user_id=user.id,previous_status=None,new_status=order.status,note='Order placed'))
 for ci,p,v,allocations,price,tax,line in lines:
  db.add(RetailOrderItem(order_id=order.id,product_id=p.id,variant_id=v.id if v else None,sku=v.sku if v else p.sku,product_name=p.name,quantity=ci.quantity,unit_price=price,tax_rate=p.tax_rate,tax_amount=tax,line_total=line+tax))
  for inventory,allocated_qty in allocations:
   inventory.reserved_quantity+=allocated_qty
   db.add(OrderInventoryReservation(order_id=order.id,inventory_id=inventory.id,quantity=allocated_qty,status='reserved'))
 db.flush()
 record_order_activity(db,order,'cod_opted' if method=='cod' else 'checkout_started')
 if method=='razorpay':
  payment_mode=(settings.PAYMENT_MODE or 'simulation').lower()
  try:
   # Prefer the retailer's explicitly selected Demo/Test or Live account.
   # Simulation is only a local-development fallback when no retailer account
   # has been configured; it never overrides stored gateway credentials.
   creds=menmozhi_credentials(db)
   gateway_mode='razorpay_test' if creds['mode']=='test' else 'razorpay_live'
  except HTTPException as gateway_error:
   if (gateway_error.status_code==503 and 'not configured' in str(gateway_error.detail).lower()
       and payment_mode=='simulation' and settings.APP_ENV.lower()!='production'):
    creds=None
    gateway_mode='simulation'
   else:
    raise
  if gateway_mode=='razorpay_live' and settings.APP_ENV.lower()!='production':
   raise HTTPException(503,'Live retailer Razorpay checkout requires APP_ENV=production')
  if gateway_mode=='simulation':
   gateway_id='SIM-'+uuid4().hex.upper()
   pay=RetailPayment(order_id=order.id,gateway='simulation',gateway_order_id=gateway_id,amount=total,currency='INR',status='created',raw_payload={'mode':'simulation','not_a_real_payment':True})
   db.add(pay)
   if user:
       for ci in cart: db.delete(ci)
   db.commit(); db.refresh(order)
   result=order_dict(order,db); result['payment']={'mode':'simulation','simulation_id':gateway_id,'amount':int(total*100),'currency':'INR','message':'Simulation only. No money will be collected.'}; return result
  creds=creds or menmozhi_credentials(db)
  if not creds['webhook_secret']: raise HTTPException(503,'Configure the retailer Razorpay webhook secret before enabling gateway payments')
  try:
   resp=requests.post(f"{creds['api_base_url']}/v1/orders",auth=(creds['key_id'],creds['key_secret']),json={'amount':int(total*100),'currency':'INR','receipt':order.order_number,'notes':{'order_id':order.id,'retailer_id':seller_id or ''}},timeout=20); resp.raise_for_status(); gateway=resp.json()
  except Exception: db.rollback(); raise HTTPException(502,'Unable to create payment order with gateway')
  pay=RetailPayment(order_id=order.id,gateway='razorpay',gateway_order_id=gateway['id'],amount=total,currency='INR',status='created'); db.add(pay)
  if user:
      for ci in cart: db.delete(ci)
  db.commit(); db.refresh(order)
  result=order_dict(order,db); result['razorpay']={'key_id':creds['key_id'],'order_id':gateway['id'],'amount':gateway['amount'],'currency':gateway['currency'],'mode':gateway_mode}; return result
 # COD is confirmed but deliberately unpaid
 if user:
     for ci in cart: db.delete(ci)
 db.commit(); db.refresh(order); notify_new_order(db, order, 'order_placed'); return order_dict(order,db)

@router.post('/payments/verify')
def verify_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay: raise HTTPException(404,'Payment not found')
 if pay.gateway!='razorpay': raise HTTPException(400,'This payment does not use Razorpay verification')
 if pay.gateway_payment_id and pay.gateway_payment_id!=data.get('razorpay_payment_id'): raise HTTPException(409,'This order is already linked to a different payment')
 creds=menmozhi_credentials(db)
 sig=hmac.new(creds['key_secret'].encode(),f"{pay.gateway_order_id}|{data.get('razorpay_payment_id','')}".encode(),hashlib.sha256).hexdigest()
 if not hmac.compare_digest(sig,str(data.get('razorpay_signature',''))): raise HTTPException(400,'Payment signature verification failed')
 try:
  gateway_payment=requests.get(f"{creds['api_base_url']}/v1/payments/{data['razorpay_payment_id']}",auth=(creds['key_id'],creds['key_secret']),timeout=15); gateway_payment.raise_for_status(); gp=gateway_payment.json()
 except Exception: raise HTTPException(502,'Unable to confirm payment status with Razorpay; order remains pending')
 if gp.get('order_id')!=pay.gateway_order_id or int(gp.get('amount',-1))!=int(money(pay.amount)*100) or gp.get('currency')!=pay.currency or gp.get('status')!='captured': raise HTTPException(409,'Razorpay payment is not captured or does not match this order amount')
 if pay.status not in ('captured','partially_refunded','refunded'):
  pay.gateway_payment_id=data['razorpay_payment_id']; pay.status='captured'; order.payment_status='paid'; previous_status=order.status; order.status='confirmed'; pay.raw_payload={'verified_by':'checkout_signature'}
  append_order_status(db,order,user,'confirmed',f'Payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
  record_order_activity(db,order,'purchase_succeeded')
  reservations=db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all()
  for r in reservations:
   inv=db.get(Inventory,r.inventory_id)
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity); inv.quantity=max(0,inv.quantity-r.quantity)
   r.status='consumed'
  ensure_invoice(db,order)
  db.commit()
  notify_new_order(db, order, 'order_placed')
 return {'verified':True,'order':order_dict(order,db)}

@router.post('/payments/abandoned')
def abandon_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 if order.payment_method!='razorpay' or order.payment_status!='pending':
  raise HTTPException(409,'Only pending online-payment orders can be marked as abandoned')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id).with_for_update())
 if not pay or pay.status in ('captured','failed','refunded','partially_refunded'):
  raise HTTPException(409,'This payment is no longer pending')
 record_order_activity(db,order,'payment_abandoned')
 db.commit()
 return {'recorded':True,'order_id':order.id}


@router.post('/payments/simulate')
def simulate_payment(data:dict,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 if (settings.PAYMENT_MODE or '').lower()!='simulation' or settings.APP_ENV.lower()=='production':
  raise HTTPException(404,'Payment simulation is disabled')
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==data.get('order_id'),RetailOrder.user_id==user.id).with_for_update())
 if not order: raise HTTPException(404,'Order not found')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==order.id, RetailPayment.gateway=='simulation').with_for_update())
 if not pay: raise HTTPException(404,'Simulation payment not found')
 outcome=str(data.get('outcome','success')).lower()
 if outcome not in ('success','failure'): raise HTTPException(400,'Outcome must be success or failure')
 if pay.status in ('captured','failed'):
  return {'simulated':True,'order':order_dict(order,db),'message':'This simulation has already been completed'}
 if outcome=='success':
  pay.status='captured'; pay.gateway_payment_id='SIM-PAY-'+uuid4().hex.upper(); pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'success'}
  order.payment_status='paid'; previous_status=order.status; order.status='confirmed'
  append_order_status(db,order,user,'confirmed',f'Simulation payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
  record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'simulation'})
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.scalar(select(Inventory).where(Inventory.id==r.inventory_id).with_for_update())
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity); inv.quantity=max(0,inv.quantity-r.quantity)
   r.status='consumed'
  ensure_invoice(db,order)
 else:
  pay.status='failed'; pay.raw_payload={'mode':'simulation','not_a_real_payment':True,'outcome':'failure'}
  order.payment_status='failed'; previous_status=order.status; order.status='payment_failed'
  append_order_status(db,order,user,'payment_failed',f'Simulation payment failed; status changed from {previous_status} to payment_failed',previous_status=previous_status)
  record_order_activity(db,order,'payment_failed',{'payment_mode':'simulation'})
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.scalar(select(Inventory).where(Inventory.id==r.inventory_id).with_for_update())
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity)
   r.status='released'
 db.commit(); db.refresh(order)
 if outcome=='success': notify_new_order(db, order, 'order_placed')
 return {'simulated':True,'order':order_dict(order,db),'message':'Simulation complete; no real payment was processed'}

@router.post('/payments/webhook')
async def razorpay_webhook(request:Request,db:Session=Depends(get_db),signature:str|None=Header(None,alias='X-Razorpay-Signature')):
 raw=await request.body()
 try: event=json.loads(raw)
 except Exception: raise HTTPException(400,'Invalid Razorpay webhook payload')
 event_type=str(event.get('event') or 'unknown')
 payload=event.get('payload') or {}
 pay=None
 if event_type in ('payment.captured','payment.failed'):
  p=((payload.get('payment') or {}).get('entity') or {})
  gateway_order=p.get('order_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
 elif event_type in ('refund.processed','refund.failed'):
  refund_payload=((payload.get('refund') or {}).get('entity') or {})
  gateway_payment=refund_payload.get('payment_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_payment_id==gateway_payment).with_for_update()) if gateway_payment else None
 else:
  return {'received':True,'ignored':True}
 if not pay:
  return {'received':True,'matched':False}
 order_for_signature=db.get(RetailOrder,pay.order_id)
 if not order_for_signature:
  return {'received':True,'matched':False}
 creds=menmozhi_credentials(db)
 if not creds['webhook_secret'] or not signature: raise HTTPException(400,'Retailer webhook signature is required')
 expected=hmac.new(creds['webhook_secret'].encode(),raw,hashlib.sha256).hexdigest()
 if not hmac.compare_digest(expected,signature): raise HTTPException(400,'Invalid retailer webhook signature')
 event_id,digest=event_identity(raw,request.headers.get('X-Razorpay-Event-Id'))
 ledger,duplicate=begin_webhook(db,'razorpay_storefront',event_id,event_type,digest)
 if duplicate: return {'received':True,'duplicate':True,'event_id':event_id}
 if event_type in ('payment.captured','payment.failed'):
  p=((payload.get('payment') or {}).get('entity') or {})
  gateway_order=p.get('order_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
  if not pay:
   finish_webhook(db,ledger,'ignored','No matching storefront payment')
   return {'received':True,'matched':False}
  order=db.scalar(select(RetailOrder).where(RetailOrder.id==pay.order_id).with_for_update())
  if not order:
   finish_webhook(db,ledger,'ignored','No matching order')
   return {'received':True,'matched':False}
  if event_type=='payment.captured':
   if int(p.get('amount',0))!=int(Decimal(str(pay.amount))*100) or p.get('currency')!=pay.currency:
    finish_webhook(db,ledger,'failed','Captured payment amount or currency does not match the order')
    raise HTTPException(409,'Captured payment amount or currency does not match the order')
   if pay.status not in ('captured','partially_refunded','refunded'):
    pay.status='captured'; pay.gateway_payment_id=p.get('id'); pay.raw_payload=event
    order.payment_status='paid'; previous_status=order.status; order.status='confirmed'
    append_order_status(db,order,None,'confirmed',f'Razorpay payment captured; status changed from {previous_status} to confirmed',previous_status=previous_status)
    record_order_activity(db,order,'purchase_succeeded',{'payment_mode':'razorpay_webhook'})
    for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
     inv=db.get(Inventory,reservation.inventory_id)
     if inv:
      inv.reserved_quantity=max(0,inv.reserved_quantity-reservation.quantity)
      inv.quantity=max(0,inv.quantity-reservation.quantity)
     reservation.status='consumed'
    ensure_invoice(db,order)
   db.commit()
   if order.payment_status in ('paid','partially_refunded','refunded'):
    notify_new_order(db,order,'order_placed')
  elif event_type=='payment.failed' and pay.status not in ('captured','partially_refunded','refunded','failed'):
   pay.status='failed'; pay.raw_payload=event; order.payment_status='failed'; previous_status=order.status; order.status='payment_failed'
   append_order_status(db,order,None,'payment_failed',f'Razorpay payment failed; status changed from {previous_status} to payment_failed',previous_status=previous_status)
   record_order_activity(db,order,'payment_failed',{'payment_mode':'razorpay_webhook'})
   for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==order.id,OrderInventoryReservation.status=='reserved')).all():
    inv=db.get(Inventory,reservation.inventory_id)
    if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-reservation.quantity)
    reservation.status='released'
   db.commit()
  finish_webhook(db,ledger,'processed')
  return {'received':True,'matched':True}
 if event_type in ('refund.processed','refund.failed'):
  refund_payload=((payload.get('refund') or {}).get('entity') or {})
  gateway_refund=refund_payload.get('id')
  gateway_payment=refund_payload.get('payment_id')
  pay=db.scalar(select(RetailPayment).where(RetailPayment.gateway_payment_id==gateway_payment).with_for_update()) if gateway_payment else None
  refund=db.scalar(select(RetailRefund).where(RetailRefund.gateway_refund_id==gateway_refund).with_for_update()) if gateway_refund else None
  if not refund and pay and refund_payload.get('amount') is not None:
   refund_amount=(Decimal(str(refund_payload.get('amount')))/Decimal('100')).quantize(CENT)
   refund=db.scalar(select(RetailRefund).where(RetailRefund.payment_id==pay.id,RetailRefund.amount==refund_amount,RetailRefund.gateway_refund_id.is_(None)).order_by(RetailRefund.created_at.desc()).with_for_update())
  if not pay or not refund:
   finish_webhook(db,ledger,'failed','Matching local refund record is not available yet')
   raise HTTPException(503,'Refund record is not available yet; retry the webhook')
  order=db.get(RetailOrder,pay.order_id)
  if not order:
   finish_webhook(db,ledger,'ignored','No matching order for refund')
   return {'received':True,'matched':False}
  refund.gateway_refund_id=refund.gateway_refund_id or gateway_refund
  refund.status='processed' if event_type=='refund.processed' else 'failed'
  db.flush()
  processed_total=db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(RetailRefund.payment_id==pay.id,RetailRefund.status=='processed')) or Decimal('0')
  previous_status=order.status
  if processed_total>=Decimal(str(pay.amount)):
   pay.status='refunded'; order.payment_status='refunded'; order.status='refunded'
  elif processed_total>0:
   pay.status='partially_refunded'; order.payment_status='partially_refunded'
   if order.status=='refunded': order.status='confirmed'
  elif event_type=='refund.failed':
   pay.status='captured'; order.payment_status='paid'
   if order.status=='refund_pending': order.status='confirmed'
  if order.status!=previous_status:
   append_order_status(db,order,None,order.status,f'Razorpay refund event {event_type}; status changed from {previous_status} to {order.status}',previous_status=previous_status)
  db.commit()
  finish_webhook(db,ledger,'processed')
  return {'received':True,'matched':True,'refund_status':refund.status}
 finish_webhook(db,ledger,'ignored')
 return {'received':True,'ignored':True,'event':event_type}

def notification_access(user:User=Depends(current_user),db:Session=Depends(get_db)):
 if user.role.code in ('admin','super_admin','end_user','manager','staff') or has_permission(db,user,'orders.view'):
  return user
 raise HTTPException(403,'Missing permission: orders.view')

@router.get('/admin/notifications/events')
def notification_events(user:User=Depends(notification_access),db:Session=Depends(get_db)):
 if user.role.code=='super_admin':
  topic='retail:notifications'
 else:
  tenant=tenant_for_user(db,user)
  topic=f'retail:notifications:{tenant.id}'
 initial={'connected':True,'user_id':user.id}
 db.close()
 return StreamingResponse(redis_event_stream(topic,initial),media_type='text/event-stream',
  headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no','Connection':'keep-alive'})

@router.get('/admin/notifications')
def admin_notifications(unread_only:bool=False,limit:int=50,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 q=select(OrderNotification).join(RetailOrder,RetailOrder.id==OrderNotification.order_id)
 filters=order_scope_filters(db,user)
 if filters:
  q=q.where(*filters)
 if unread_only: q=q.where(OrderNotification.is_read.is_(False))
 rows=db.scalars(q.order_by(OrderNotification.created_at.desc()).limit(min(max(limit,1),100))).all()
 unread_query=select(func.count(OrderNotification.id)).join(RetailOrder,RetailOrder.id==OrderNotification.order_id).where(OrderNotification.is_read.is_(False))
 if filters:
  unread_query=unread_query.where(*filters)
 unread=db.scalar(unread_query) or 0
 return {'items':[{'id':n.id,'order_id':n.order_id,'event':n.event,'title':n.title,'message':n.message,'details':n.details,'is_read':n.is_read,'email_status':n.email_status,'whatsapp_status':n.whatsapp_status,'created_at':n.created_at} for n in rows],'unread_count':unread}

@router.patch('/admin/notifications/{notification_id}/read')
def mark_notification_read(notification_id:str,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 n=db.scalar(select(OrderNotification).join(RetailOrder,RetailOrder.id==OrderNotification.order_id).where(
  OrderNotification.id==notification_id,*order_scope_filters(db,user)
 ))
 if not n: raise HTTPException(404,'Notification not found')
 n.is_read=True; db.commit()
 return {'id':n.id,'is_read':True}

@router.post('/admin/notifications/read-all')
def mark_all_notifications_read(user:User=Depends(notification_access),db:Session=Depends(get_db)):
 scoped_order_ids=select(RetailOrder.id).where(*order_scope_filters(db,user))
 db.query(OrderNotification).filter(
  OrderNotification.is_read.is_(False),
  OrderNotification.order_id.in_(scoped_order_ids),
 ).update({OrderNotification.is_read:True},synchronize_session=False)
 db.commit(); return {'ok':True}

@router.get('/orders')
def my_orders(user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 rows=db.scalars(select(RetailOrder).where(RetailOrder.user_id==user.id).order_by(RetailOrder.created_at.desc())).all(); return [order_dict(x,db) for x in rows]
@router.get('/orders/{order_id}')
def my_order(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not o: raise HTTPException(404,'Order not found')
 return order_dict(o,db)

@router.get('/orders/{order_id}/invoice')
def download_invoice(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not order or order.payment_status not in ('paid','refunded'): raise HTTPException(404,'Invoice is not available')
 invoice=db.scalar(select(RetailInvoice).where(RetailInvoice.order_id==order.id))
 if not invoice: invoice=ensure_invoice(db,order); db.commit()
 path=Path(invoice.file_path)
 if not path.exists(): raise HTTPException(404,'Invoice file is missing')
 return FileResponse(path,media_type='application/pdf',filename=f'{invoice.invoice_number}.pdf')

def require_order_management(db,user):
 if user.role.code in ('admin','super_admin'):
  return
 if not has_permission(db,user,'orders.manage'):
  raise HTTPException(403,'Missing permission: orders.manage')


def order_scope_filters(db,user):
 if not hasattr(user,"tenant_id"):
  return legacy_order_scope_filters(db,user)
 if user.role.code=='super_admin':
  return []
 tenant=tenant_for_user(db,user)
 owner_id=tenant.owner_user_id
 tenant_id=tenant.id
 buyer_account=aliased(User)
 buyer_matches=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(buyer_account.tenant_id==tenant_id,buyer_account.retailer_id==owner_id,buyer_account.parent_user_id==owner_id),
 ))
 buyer_conflicts=exists(select(buyer_account.id).where(
  buyer_account.id==RetailOrder.user_id,
  or_(
   and_(buyer_account.tenant_id.is_not(None),buyer_account.tenant_id!=tenant_id),
   and_(buyer_account.retailer_id.is_not(None),buyer_account.retailer_id!=owner_id),
   and_(buyer_account.tenant_id.is_(None),buyer_account.retailer_id.is_(None),
        buyer_account.parent_user_id.is_not(None),buyer_account.parent_user_id!=owner_id),
  ),
 ))
 product_matches=exists(
  select(RetailOrderItem.id).join(Product,Product.id==RetailOrderItem.product_id).where(
   RetailOrderItem.order_id==RetailOrder.id,
   or_(Product.tenant_id==tenant_id,Product.retailer_id==owner_id),
  )
 )
 product_conflicts=exists(
  select(RetailOrderItem.id).join(Product,Product.id==RetailOrderItem.product_id).where(
   RetailOrderItem.order_id==RetailOrder.id,
   or_(
    and_(Product.tenant_id.is_not(None),Product.tenant_id!=tenant_id),
    and_(Product.tenant_id.is_(None),Product.retailer_id.is_not(None),Product.retailer_id!=owner_id),
   ),
  )
 )
 branch_matches=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,
  or_(Branch.tenant_id==tenant_id,Branch.retailer_id==owner_id),
 ))
 branch_conflicts=exists(select(Branch.id).where(
  Branch.id==RetailOrder.branch_id,
  or_(
   and_(Branch.tenant_id.is_not(None),Branch.tenant_id!=tenant_id),
   and_(Branch.tenant_id.is_(None),Branch.retailer_id.is_not(None),Branch.retailer_id!=owner_id),
  ),
 ))
 reservation_matches=exists(
  select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id).where(
   OrderInventoryReservation.order_id==RetailOrder.id,
   or_(Branch.tenant_id==tenant_id,Branch.retailer_id==owner_id),
  )
 )
 reservation_conflicts=exists(
  select(OrderInventoryReservation.id).join(Inventory,Inventory.id==OrderInventoryReservation.inventory_id)
  .join(Branch,Branch.id==Inventory.branch_id).where(
   OrderInventoryReservation.order_id==RetailOrder.id,
   or_(
    and_(Branch.tenant_id.is_not(None),Branch.tenant_id!=tenant_id),
    and_(Branch.tenant_id.is_(None),Branch.retailer_id.is_not(None),Branch.retailer_id!=owner_id),
   ),
  )
 )
 legacy_owned=and_(
  RetailOrder.tenant_id.is_(None),
  RetailOrder.retailer_id.is_(None),
  ~buyer_conflicts,~product_conflicts,~branch_conflicts,~reservation_conflicts,
  or_(buyer_matches,product_matches,branch_matches,reservation_matches),
 )
 filters=[or_(RetailOrder.tenant_id==tenant_id,and_(RetailOrder.tenant_id.is_(None),RetailOrder.retailer_id==owner_id),legacy_owned)]
 if user.role.code not in ('admin','super_admin'):
  branch_ids=list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id==user.id)).all())
  if branch_ids:
   filters.append(or_(RetailOrder.branch_id.is_(None),RetailOrder.branch_id.in_(branch_ids)))
 return filters


def order_is_in_scope(db,user,order_id):
 return bool(db.scalar(select(RetailOrder.id).where(
  RetailOrder.id==order_id,*order_scope_filters(db,user)
 ).limit(1)))


def build_admin_order_query(db,user,status=None,payment_status=None,payment_method=None,date_from=None,date_to=None,search=None):
 q=select(RetailOrder,User).outerjoin(User,User.id==RetailOrder.user_id).where(*order_scope_filters(db,user))
 if status: q=q.where(RetailOrder.status==status)
 if payment_status: q=q.where(RetailOrder.payment_status==payment_status)
 if payment_method: q=q.where(RetailOrder.payment_method==payment_method)
 if date_from:
  start=datetime.combine(date_from,datetime.min.time(),tzinfo=timezone.utc)
  q=q.where(RetailOrder.created_at>=start)
 if date_to:
  end=datetime.combine(date_to+timedelta(days=1),datetime.min.time(),tzinfo=timezone.utc)
  q=q.where(RetailOrder.created_at<end)
 if search and search.strip():
  needle='%'+search.strip()+'%'
  q=q.where(or_(RetailOrder.order_number.ilike(needle),User.full_name.ilike(needle),User.email.ilike(needle),RetailOrder.guest_name.ilike(needle),RetailOrder.guest_email.ilike(needle),RetailOrder.guest_phone.ilike(needle)))
 return q


@router.get('/admin/orders')
def admin_orders(status:str|None=None,payment_status:str|None=None,payment_method:str|None=None,
 date_from:date|None=None,date_to:date|None=None,search:str|None=None,
 page:int=1,page_size:int=20,user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=build_admin_order_query(db,user,status,payment_status,payment_method,date_from,date_to,search)
 total=db.scalar(select(func.count()).select_from(q.subquery())) or 0
 rows=db.execute(q.order_by(RetailOrder.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[order_dict(order,db) for order,customer in rows],'total':total,'page':page,'page_size':page_size,'pages':(total+page_size-1)//page_size}


def make_orders_xlsx(headers,rows):
 def column_name(number):
  result=''
  while number:
   number,remainder=divmod(number-1,26)
   result=chr(65+remainder)+result
  return result
 def cell_xml(reference,value):
  if value is None: return f'<c r="{reference}"/>'
  if isinstance(value,(int,float,Decimal)) and not isinstance(value,bool):
   return f'<c r="{reference}"><v>{value}</v></c>'
  return f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'
 all_rows=[headers]+rows
 xml_rows=[]
 for row_number,row in enumerate(all_rows,1):
  cells=''.join(cell_xml(f'{column_name(index)}{row_number}',value) for index,value in enumerate(row,1))
  xml_rows.append(f'<row r="{row_number}">{cells}</row>')
 last_cell=f'{column_name(len(headers))}{max(1,len(all_rows))}'
 worksheet=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
  '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
  '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
  f'<dimension ref="A1:{last_cell}"/><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
 output=BytesIO()
 with ZipFile(output,'w',ZIP_DEFLATED) as workbook:
  workbook.writestr('[Content_Types].xml','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>''')
  workbook.writestr('_rels/.rels','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>''')
  workbook.writestr('xl/workbook.xml','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>''')
  workbook.writestr('xl/_rels/workbook.xml.rels','''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>''')
  workbook.writestr('xl/worksheets/sheet1.xml',worksheet)
 return output.getvalue()


@router.get('/admin/orders/export')
def export_admin_orders(status:str|None=None,payment_status:str|None=None,payment_method:str|None=None,
 date_from:date|None=None,date_to:date|None=None,search:str|None=None,
 user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 q=build_admin_order_query(db,user,status,payment_status,payment_method,date_from,date_to,search)
 records=db.execute(q.order_by(RetailOrder.created_at.desc())).all()
 rows=[]
 for order,customer in records:
  items=db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id==order.id)).all()
  item_summary='; '.join(f'{item.product_name} ({item.sku}) × {item.quantity}' for item in items)
  address=order.address_snapshot or {}
  delivery=', '.join(str(address.get(key) or '') for key in ('line1','line2','city','state','pincode','country')).strip(', ')
  created=order.created_at.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC') if order.created_at else ''
  rows.append([order.order_number,created,customer.full_name if customer else (order.guest_name or address.get('recipient_name','Guest')),customer.email if customer else (order.guest_email or ''),address.get('phone') or (order.guest_phone or ''),
   item_summary,sum(int(item.quantity or 0) for item in items),order.subtotal,order.discount,
   order.tax_amount,order.shipping_amount,order.total,order.currency,order.payment_method,
   order.payment_status,order.status,order.retailer_id or '',order.branch_id or '',delivery,order.notes or ''])
 headers=['Order number','Created at (UTC)','Customer','Email','Phone','Items','Units','Subtotal','Discount','Tax','Shipping','Total','Currency','Payment method','Payment status','Fulfilment status','Retailer ID','Branch ID','Delivery address','Customer instructions']
 data=make_orders_xlsx(headers,rows)
 stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
 return StreamingResponse(BytesIO(data),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  headers={'Content-Disposition':f'attachment; filename="retail-orders-{stamp}.xlsx"'})

@router.patch('/admin/orders/{order_id}')
def update_order(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 new=data.get('status'); allowed={'processing','packed','ready_for_pickup','shipped','in_transit','delivered','collected','cancelled'}
 if new not in allowed: raise HTTPException(400,'Invalid order status')
 if new=='cancelled' and o.payment_status=='paid': raise HTTPException(409,'Paid orders require the refund workflow before cancellation')
 if new=='cancelled':
  for r in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==o.id,OrderInventoryReservation.status=='reserved')).all():
   inv=db.get(Inventory,r.inventory_id)
   if inv: inv.reserved_quantity=max(0,inv.reserved_quantity-r.quantity)
   r.status='released'
 previous=o.status
 o.status=new
 append_order_status(db,o,user,new,f'Fulfilment status changed from {previous} to {new}. {str(data.get("note") or "").strip()}',previous_status=previous)
 db.commit(); return order_dict(o,db)

@router.patch('/admin/orders/{order_id}/payment')
def settle_cod_payment(order_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 require_order_management(db,user)
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id).with_for_update())
 if not o or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 if o.payment_method!='cod' or o.payment_status!='pending': raise HTTPException(409,'Only unpaid Cash on Delivery orders can be marked paid here')
 if data.get('payment_status')!='paid': raise HTTPException(400,'Set payment_status to paid after confirming receipt')
 note=str(data.get('note') or '').strip()
 reference=str(data.get('reference') or '').strip()
 if len(note)>500 or len(reference)>120: raise HTTPException(400,'Payment note or reference is too long')
 o.payment_status='paid'
 previous_order_status=o.status
 if o.status=='pending_payment': o.status='confirmed'
 for reservation in db.scalars(select(OrderInventoryReservation).where(OrderInventoryReservation.order_id==o.id,OrderInventoryReservation.status=='reserved')).all():
  inventory=db.get(Inventory,reservation.inventory_id)
  if inventory:
   inventory.reserved_quantity=max(0,inventory.reserved_quantity-reservation.quantity)
   inventory.quantity=max(0,inventory.quantity-reservation.quantity)
  reservation.status='consumed'
 ensure_invoice(db,o)
 payment_note=f"Payment marked paid by {user.full_name} ({user.email}) via {o.payment_method.upper()}."
 if reference: payment_note+=f" Reference: {reference}."
 if note: payment_note+=f" Note: {note}"
 db.add(RetailOrderStatusEvent(order_id=o.id,actor_user_id=user.id,previous_status='payment_pending',new_status='payment_paid',note=payment_note))
 if o.status!=previous_order_status:
  append_order_status(db,o,user,o.status,'Order confirmed after payment was marked paid.',previous_status=previous_order_status)
 record_order_activity(db,o,'purchase_succeeded',{'payment_mode':o.payment_method,'manually_marked_paid':True,'payment_reference':reference or None})
 db.commit()
 return order_dict(o,db)

@router.post('/admin/orders/{order_id}/refund')
def refund_order(order_id:str,data:dict,user:User=Depends(allow_roles('admin','super_admin')),db:Session=Depends(get_db)):
 o=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id))
 if not o or o.payment_status!='paid': raise HTTPException(400,'Only paid orders can be refunded')
 pay=db.scalar(select(RetailPayment).where(RetailPayment.order_id==o.id,RetailPayment.status.in_(['captured','partially_refunded'])))
 if not pay: raise HTTPException(404,'Captured payment not found')
 previous_status=o.status
 amount=money(data.get('amount',o.total)); reason=str(data.get('reason','Customer refund request')).strip()
 if amount<=0 or amount>money(o.total): raise HTTPException(400,'Invalid refund amount')
 already= db.scalar(select(func.coalesce(func.sum(RetailRefund.amount),0)).where(RetailRefund.payment_id==pay.id)) or 0
 if money(already)+amount>money(pay.amount): raise HTTPException(409,'Refund amount exceeds the remaining captured amount')
 creds=menmozhi_credentials(db)
 try:
  r=requests.post(f"{creds['api_base_url']}/v1/payments/{pay.gateway_payment_id}/refund",auth=(creds['key_id'],creds['key_secret']),json={'amount':int(amount*100),'notes':{'reason':reason,'order_number':o.order_number}},timeout=20); r.raise_for_status(); result=r.json()
 except Exception: raise HTTPException(502,'Unable to create refund with payment gateway')
 refund=RetailRefund(payment_id=pay.id,gateway_refund_id=result.get('id'),amount=amount,status=result.get('status','processed'),reason=reason); db.add(refund)
 if money(already)+amount==money(pay.amount) and result.get('status')=='processed': o.payment_status='refunded'; o.status='refunded'; pay.status='refunded'
 else: pay.status='partially_refunded'
 if result.get('status')!='processed' and money(already)+amount==money(pay.amount): o.status='refund_pending'
 if o.status!=previous_status:
  append_order_status(db,o,user,o.status,f'Refund status updated: {reason}',previous_status=previous_status)
 db.commit(); return {'refund_id':refund.id,'gateway_refund_id':refund.gateway_refund_id,'status':refund.status,'amount':str(amount)}


@router.get('/orders/{order_id}/history')
def customer_order_history(order_id:str,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 order=db.scalar(select(RetailOrder).where(RetailOrder.id==order_id,RetailOrder.user_id==user.id))
 if not order: raise HTTPException(404,'Order not found')
 rows=db.scalars(select(RetailOrderStatusEvent).where(RetailOrderStatusEvent.order_id==order.id).order_by(RetailOrderStatusEvent.created_at)).all()
 return {'order_id':order.id,'order_number':order.order_number,'current_status':order.status,'events':[{'id':x.id,'previous_status':x.previous_status,'status':x.new_status,'note':x.note,'created_at':x.created_at} for x in rows]}


@router.get('/admin/orders/{order_id}/history')
def admin_order_history(order_id:str,user:User=Depends(orders_view_access),db:Session=Depends(get_db)):
 order=db.get(RetailOrder,order_id)
 if not order or not order_is_in_scope(db,user,order_id): raise HTTPException(404,'Order not found')
 rows=db.execute(select(RetailOrderStatusEvent,User).outerjoin(User,User.id==RetailOrderStatusEvent.actor_user_id).where(RetailOrderStatusEvent.order_id==order.id).order_by(RetailOrderStatusEvent.created_at)).all()
 return {'order_id':order.id,'order_number':order.order_number,'current_status':order.status,'events':[{'id':e.id,'previous_status':e.previous_status,'status':e.new_status,'note':e.note,'actor_name':actor.full_name if actor else 'System','actor_email':actor.email if actor else None,'created_at':e.created_at} for e,actor in rows]}


@router.get('/activity')
def my_commerce_activity(page:int=1,page_size:int=30,event_type:str|None=None,user:User=Depends(shopper_user),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=select(CommerceActivityEvent).where(CommerceActivityEvent.user_id==user.id)
 if event_type=='wishlist': q=q.where(CommerceActivityEvent.event_type.like('wishlist_%'))
 elif event_type=='cart': q=q.where(CommerceActivityEvent.event_type.like('cart_%'))
 elif event_type: q=q.where(CommerceActivityEvent.event_type==event_type)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.scalars(q.order_by(CommerceActivityEvent.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[{'id':x.id,'event_type':x.event_type,'product_id':x.product_id,'variant_id':x.variant_id,'product_name':x.product_name,'sku':x.sku,'variant_name':x.variant_name,'quantity':x.quantity,'unit_price':str(x.unit_price) if x.unit_price is not None else None,'currency':x.currency,'created_at':x.created_at} for x in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}


@router.get('/admin/activity')
def admin_commerce_activity(page:int=1,page_size:int=30,event_type:str|None=None,query:str|None=None,
                            start_date:str|None=None,end_date:str|None=None,
                            user:User=Depends(notification_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 base=select(CommerceActivityEvent,User).join(User,User.id==CommerceActivityEvent.user_id)
 filters=[]
 if start_date:
  try: filters.append(CommerceActivityEvent.created_at>=datetime.strptime(start_date,'%Y-%m-%d').replace(tzinfo=timezone.utc))
  except ValueError: raise HTTPException(400,'Start date must use YYYY-MM-DD')
 if end_date:
  try: filters.append(CommerceActivityEvent.created_at<datetime.strptime(end_date,'%Y-%m-%d').replace(tzinfo=timezone.utc)+timedelta(days=1))
  except ValueError: raise HTTPException(400,'End date must use YYYY-MM-DD')
 if query:
  term=f'%{query.strip()}%'
  filters.append((User.full_name.ilike(term))|(User.email.ilike(term))|(User.phone.ilike(term))|(CommerceActivityEvent.product_name.ilike(term))|(CommerceActivityEvent.sku.ilike(term)))
 summary_rows=db.execute(select(CommerceActivityEvent.event_type,func.count()).join(User,User.id==CommerceActivityEvent.user_id).where(*filters).group_by(CommerceActivityEvent.event_type)).all()
 counts={kind:int(count) for kind,count in summary_rows}
 unique_customers=int(db.scalar(select(func.count(func.distinct(CommerceActivityEvent.user_id))).join(User,User.id==CommerceActivityEvent.user_id).where(*filters)) or 0)
 summary={
  'total_events':sum(counts.values()),'unique_customers':unique_customers,
  'tryon_clicks':counts.get('tryon_clicked',0),'wishlist_adds':counts.get('wishlist_added',0),
  'cart_adds':counts.get('cart_added',0),'checkout_started':counts.get('checkout_started',0),
  'cod_opted':counts.get('cod_opted',0),'payment_failures':counts.get('payment_failed',0),
  'payment_abandoned':counts.get('payment_abandoned',0),'purchases_succeeded':counts.get('purchase_succeeded',0),
 }
 q=base.where(*filters) if filters else base
 if event_type=='wishlist': q=q.where(CommerceActivityEvent.event_type.like('wishlist_%'))
 elif event_type=='cart': q=q.where(CommerceActivityEvent.event_type.like('cart_%'))
 elif event_type: q=q.where(CommerceActivityEvent.event_type==event_type)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.execute(q.order_by(CommerceActivityEvent.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {
  'items':[{'id':e.id,'event_type':e.event_type,'product_id':e.product_id,'variant_id':e.variant_id,
   'product_name':e.product_name,'sku':e.sku,'variant_name':e.variant_name,'quantity':e.quantity,
   'unit_price':str(e.unit_price) if e.unit_price is not None else None,'currency':e.currency,
   'extra_data':e.extra_data or {},'created_at':e.created_at,'user_id':shopper.id,
   'user_name':shopper.full_name,'user_email':shopper.email,'user_phone':shopper.phone,
   'user_role':shopper.role.code} for e,shopper in rows],
  'summary':summary,'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size
 }


def _issue_dict(issue,user,include_internal=False):
 return {'id':issue.id,'issue_number':issue.issue_number,'subject':issue.subject,'category':issue.category,'description':issue.description,'status':issue.status,'priority':issue.priority,'order_id':issue.order_id,'assigned_to_user_id':issue.assigned_to_user_id,'resolution_note':issue.resolution_note,'created_at':issue.created_at,'updated_at':issue.updated_at,'resolved_at':issue.resolved_at,'customer':{'id':user.id,'name':user.full_name,'email':user.email,'phone':user.phone} if user else None}


@router.get('/issues')
def customer_issues(user:User=Depends(current_user),db:Session=Depends(get_db)):
 rows=db.scalars(select(CustomerIssue).where(CustomerIssue.user_id==user.id).order_by(CustomerIssue.created_at.desc())).all()
 return [_issue_dict(x,user) for x in rows]


@router.post('/issues')
def create_customer_issue(data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 subject=str(data.get('subject','')).strip()
 description=str(data.get('description','')).strip()
 category=str(data.get('category','general')).strip().lower()
 allowed_categories={'order','delivery','payment','product','return_refund','tryon','technical','general'}
 if len(subject)<4 or len(subject)>180: raise HTTPException(400,'Issue subject must be between 4 and 180 characters')
 if len(description)<10 or len(description)>5000: raise HTTPException(400,'Issue description must be between 10 and 5000 characters')
 if category not in allowed_categories: raise HTTPException(400,'Choose a valid issue category')
 order_id=data.get('order_id')
 if order_id:
  order_query=select(RetailOrder.id).where(RetailOrder.id==order_id)
  if user.role.code=='customer': order_query=order_query.where(RetailOrder.user_id==user.id)
  if not db.scalar(order_query): raise HTTPException(404,'The selected order was not found')
 issue=CustomerIssue(issue_number='ISS-'+datetime.now(timezone.utc).strftime('%y%m%d')+'-'+uuid4().hex[:7].upper(),
  user_id=user.id,order_id=order_id,subject=subject,category=category,description=description,status='open',priority='normal')
 db.add(issue); db.flush()
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=description,is_internal=False))
 db.commit()
 return _issue_dict(issue,user)


@router.get('/issues/{issue_id}')
def customer_issue_detail(issue_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
 issue=db.scalar(select(CustomerIssue).where(CustomerIssue.id==issue_id,CustomerIssue.user_id==user.id))
 if not issue: raise HTTPException(404,'Issue not found')
 messages_query=select(CustomerIssueMessage).where(CustomerIssueMessage.issue_id==issue.id)
 if user.role.code not in ('admin','super_admin'): messages_query=messages_query.where(CustomerIssueMessage.is_internal.is_(False))
 messages=db.scalars(messages_query.order_by(CustomerIssueMessage.created_at)).all()
 return {**_issue_dict(issue,user),'messages':[{'id':m.id,'message':m.message,'sender':'You' if m.sender_user_id==user.id else 'Support','created_at':m.created_at} for m in messages]}


@router.post('/issues/{issue_id}/messages')
def customer_issue_message(issue_id:str,data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
 issue=db.scalar(select(CustomerIssue).where(CustomerIssue.id==issue_id,CustomerIssue.user_id==user.id).with_for_update())
 if not issue: raise HTTPException(404,'Issue not found')
 if user.role.code not in ('admin','super_admin') and issue.status in ('resolved','closed'): raise HTTPException(409,'This issue is closed. Open a new issue for further help.')
 message=str(data.get('message','')).strip()
 if len(message)<2 or len(message)>5000: raise HTTPException(400,'Message must be between 2 and 5000 characters')
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=message,is_internal=False))
 issue.status='open' if issue.status=='waiting_customer' else issue.status
 issue.updated_at=datetime.now(timezone.utc)
 db.commit()
 return {'sent':True,'issue_id':issue.id}


@router.get('/admin/issues')
def admin_issues(status:str|None=None,priority:str|None=None,page:int=1,page_size:int=25,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 page=max(1,page);page_size=min(100,max(1,page_size))
 q=select(CustomerIssue,User).join(User,User.id==CustomerIssue.user_id)
 if status: q=q.where(CustomerIssue.status==status)
 if priority: q=q.where(CustomerIssue.priority==priority)
 total=int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
 rows=db.execute(q.order_by(CustomerIssue.updated_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
 return {'items':[{**_issue_dict(issue,shopper),'customer':{'id':shopper.id,'name':shopper.full_name,'email':shopper.email,'phone':shopper.phone}} for issue,shopper in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}


@router.get('/admin/issues/{issue_id}')
def admin_issue_detail(issue_id:str,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 result=db.execute(select(CustomerIssue,User).join(User,User.id==CustomerIssue.user_id).where(CustomerIssue.id==issue_id)).first()
 if not result: raise HTTPException(404,'Issue not found')
 issue,shopper=result
 messages=db.execute(select(CustomerIssueMessage,User).outerjoin(User,User.id==CustomerIssueMessage.sender_user_id).where(CustomerIssueMessage.issue_id==issue.id).order_by(CustomerIssueMessage.created_at)).all()
 return {**_issue_dict(issue,shopper),'messages':[{'id':m.id,'message':m.message,'sender_name':sender.full_name if sender else 'System','sender_role':sender.role.code if sender else 'system','is_internal':m.is_internal,'created_at':m.created_at} for m,sender in messages]}


@router.post('/admin/issues/{issue_id}/messages')
def admin_issue_message(issue_id:str,data:dict,internal:bool=False,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 issue=db.get(CustomerIssue,issue_id)
 if not issue: raise HTTPException(404,'Issue not found')
 message=str(data.get('message','')).strip()
 if len(message)<2 or len(message)>5000: raise HTTPException(400,'Message must be between 2 and 5000 characters')
 db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=message,is_internal=bool(internal)))
 issue.updated_at=datetime.now(timezone.utc)
 db.commit()
 return {'sent':True,'issue_id':issue.id,'internal':bool(internal)}


@router.patch('/admin/issues/{issue_id}')
def update_customer_issue(issue_id:str,data:dict,user:User=Depends(notification_access),db:Session=Depends(get_db)):
 issue=db.get(CustomerIssue,issue_id)
 if not issue: raise HTTPException(404,'Issue not found')
 allowed_status={'open','in_progress','waiting_customer','resolved','closed'}
 allowed_priority={'low','normal','high','urgent'}
 previous=issue.status
 new_status=data.get('status',issue.status)
 priority=data.get('priority',issue.priority)
 if new_status not in allowed_status: raise HTTPException(400,'Invalid issue status')
 if priority not in allowed_priority: raise HTTPException(400,'Invalid issue priority')
 issue.status=new_status; issue.priority=priority
 if 'assigned_to_user_id' in data:
  assigned=data.get('assigned_to_user_id')
  if assigned and not db.get(User,assigned): raise HTTPException(404,'Assigned user not found')
  issue.assigned_to_user_id=assigned
 if 'resolution_note' in data: issue.resolution_note=str(data.get('resolution_note') or '')[:5000] or None
 if new_status in ('resolved','closed'):
  issue.resolved_at=issue.resolved_at or datetime.now(timezone.utc)
 else: issue.resolved_at=None
 issue.updated_at=datetime.now(timezone.utc)
 note=str(data.get('message','')).strip()
 if note:
  if len(note)>5000: raise HTTPException(400,'Issue note is too long')
  db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=note,is_internal=bool(data.get('internal',False))))
 elif new_status!=previous:
  db.add(CustomerIssueMessage(issue_id=issue.id,sender_user_id=user.id,message=f'Status updated from {previous} to {new_status}.',is_internal=False))
 db.commit()
 return {'updated':True,'issue_id':issue.id,'previous_status':previous,'status':issue.status}
