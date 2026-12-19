from datetime import datetime, timezone, date, time, timedelta
from decimal import Decimal
from pathlib import Path
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from fastapi.responses import FileResponse
from sqlalchemy import select, or_, and_, func, exists
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.config import settings
from app.models import User, Branch, UserBranchAccess, AuditLog, Tenant, RetailerSubscription
from app.models.catalog import Category, Product, ProductVariant, ProductImage, ProductApproval, Inventory, StockMovement
from app.schemas.catalog import CategoryIn, ProductIn, ProductCreateIn, VariantIn, ImageIn, StockAdjustmentIn, ApprovalIn
from app.api.deps import current_user, has_permission, allowed_branch_ids
from app.core.storage import PRODUCT_UPLOADS
from app.services.tenancy import tenant_for_user, tenant_setting
from app.services.vto_eligibility import vto_category_allowed

router=APIRouter()

def validate_product_delivery_fee(attributes):
    attributes = dict(attributes or {})
    try:
        fee = Decimal(str(attributes.get('delivery_fee', 0) or 0))
    except Exception:
        raise HTTPException(400, 'Product delivery fee must be a valid amount.')
    if not fee.is_finite() or fee < 0 or fee > Decimal('10000000'):
        raise HTTPException(400, 'Product delivery fee must be between ₹0 and ₹1,00,00,000.')
    attributes['delivery_fee'] = str(fee.quantize(Decimal('0.01')))
    return attributes

def require(user, db, permission):
    if user.role.code not in ('admin','super_admin') and not has_permission(db,user,permission):
        raise HTTPException(403, f'Missing permission: {permission}')

def require_product_subscription(db, tenant):
    """Retailers need an active plan unless Super Admin granted a product exemption."""
    if tenant is None:
        return
    if tenant.products_subscription_exempt:
        return
    active = db.scalar(select(RetailerSubscription.id).where(
        RetailerSubscription.tenant_id == tenant.id,
        RetailerSubscription.status == "active",
    ).limit(1))
    if not active:
        raise HTTPException(
            403,
            "An active retailer subscription is required to add products. Please subscribe or contact Menmozhi Super Admin."
        )


def require_retailer_tryon_activation(user, db, tenant_id=None):
    if user.role.code == "super_admin":
        return
    tenant=tenant_for_user(db,user,required=False)
    if not tenant or (tenant_id and tenant.id!=tenant_id):
        raise HTTPException(403,"Retailer store context is required to enable Virtual Try-On.")
    feature=tenant_setting(db,tenant.id,"virtual_tryon",{})
    if not feature.get("enabled",False) or not feature.get("retailer_enabled",False):
        raise HTTPException(403,"Virtual Try-On must be activated by Super Admin and enabled in Storefront Settings before selecting it on products.")


def require_product_media(user, db):
    if user.role.code not in ('admin','super_admin') and not (has_permission(db,user,'product.edit') or has_permission(db,user,'product.create')):
        raise HTTPException(403, 'Missing permission: product.edit or product.create')

def retailer_owner_id(user, db=None):
    if user.role.code == "super_admin":
        return None
    if db is not None:
        tenant=tenant_for_user(db,user,required=False)
        if tenant:
            return tenant.owner_user_id
    return getattr(user,"retailer_id",None) or (user.id if user.role.code=="admin" else None) or getattr(user,"parent_user_id",None)


def require_product_owner(product,user,db=None,*,allow_shared_read=False):
    """Enforce retailer ownership; platform-wide products remain Super Admin only."""
    if user.role.code == "super_admin":
        return
    # Keep direct legacy helper calls working for simple, non-ORM catalogue
    # fixtures. All API routes pass a DB session and enforce real tenant IDs.
    if db is None and not hasattr(product,"tenant_id"):
        return
    if db is None:
        raise HTTPException(404,"Product not found")
    tenant=tenant_for_user(db,user)
    # Older catalogue rows may predate tenant_id. Resolve them only when their
    # retailer_id/created_by matches this tenant's owner.
    if product.tenant_id:
        owned = product.tenant_id == tenant.id
    else:
        owned = tenant.owner_user_id in {product.retailer_id, product.created_by}
    if not owned:
        raise HTTPException(404,"Product not found")

def initial_product_publication(user):
    """Admins publish showroom products immediately; staff submissions await approval."""
    role_code = getattr(getattr(user, "role", None), "code", None)
    if role_code in ("admin", "super_admin"):
        return "approved", True
    return "pending_approval", False

def validate_unique_sku(db, sku, *, tenant_id=None, product_id=None, variant_id=None):
    product_q=select(Product.id).where(Product.sku==sku)
    variant_q=select(ProductVariant.id).where(ProductVariant.sku==sku)
    if tenant_id:
        product_q=product_q.where(Product.tenant_id==tenant_id)
        variant_q=variant_q.where(ProductVariant.tenant_id==tenant_id)
    else:
        product_q=product_q.where(Product.tenant_id.is_(None))
        variant_q=variant_q.where(ProductVariant.tenant_id.is_(None))
    if product_id: product_q=product_q.where(Product.id!=product_id)
    if variant_id: variant_q=variant_q.where(ProductVariant.id!=variant_id)
    if db.scalar(product_q) or db.scalar(variant_q):
        raise HTTPException(409, 'SKU already exists in this store')

def validate_unique_barcode(db, barcode, *, tenant_id=None, product_id=None, variant_id=None):
    if not barcode:
        return
    product_q=select(Product.id).where(Product.barcode==barcode)
    variant_q=select(ProductVariant.id).where(ProductVariant.barcode==barcode)
    if tenant_id:
        product_q=product_q.where(Product.tenant_id==tenant_id)
        variant_q=variant_q.where(ProductVariant.tenant_id==tenant_id)
    else:
        product_q=product_q.where(Product.tenant_id.is_(None))
        variant_q=variant_q.where(ProductVariant.tenant_id.is_(None))
    if product_id: product_q=product_q.where(Product.id!=product_id)
    if variant_id: variant_q=variant_q.where(ProductVariant.id!=variant_id)
    if db.scalar(product_q) or db.scalar(variant_q):
        raise HTTPException(409, 'Barcode already exists in this store')

def check_branch_access(db, user, branch_id):
    if not branch_id:
        return
    branch=db.get(Branch, branch_id)
    if not branch or not branch.is_active:
        raise HTTPException(400, 'Selected branch is not active or does not exist')
    if user.role.code != "super_admin":
        tenant=tenant_for_user(db,user)
        if branch.tenant_id != tenant.id:
            raise HTTPException(403,"Branch belongs to another retailer")
        scope=allowed_branch_ids(db,user)
        if scope is not None and scope and branch_id not in scope:
            raise HTTPException(403,"Branch access denied")

def set_initial_stock(db, user, product, branch_id, quantity, *, reason):
    require(user,db,'inventory.update')
    check_branch_access(db,user,branch_id)
    inv=db.scalar(select(Inventory).where(
        Inventory.product_id==product.id,
        Inventory.variant_id.is_(None),
        Inventory.branch_id==branch_id
    ).with_for_update())
    if inv is None:
        inv=Inventory(product_id=product.id,variant_id=None,branch_id=branch_id,quantity=0,reserved_quantity=0)
        db.add(inv); db.flush()
    previous=inv.quantity
    new_qty=int(quantity)
    if new_qty < inv.reserved_quantity:
        raise HTTPException(409, 'Stock cannot be set below the quantity already reserved')
    delta=new_qty-previous
    if delta:
        inv.quantity=new_qty
        db.add(StockMovement(
            product_id=product.id,variant_id=None,branch_id=branch_id,
            movement_type='opening' if previous==0 else 'adjustment',
            quantity_delta=delta,balance_after=new_qty,
            reason=reason,actor_user_id=user.id
        ))

def product_dict(p, db):
    imgs=db.scalars(select(ProductImage).where(ProductImage.product_id==p.id).order_by(ProductImage.sort_order)).all()
    variants=db.scalars(select(ProductVariant).where(ProductVariant.product_id==p.id,ProductVariant.is_active.is_(True))).all()
    category=db.get(Category,p.category_id) if p.category_id else None
    retailer_tenant=db.get(Tenant,p.tenant_id) if p.tenant_id else None
    stock_total=int(db.scalar(select(func.coalesce(func.sum(Inventory.quantity),0)).where(Inventory.product_id==p.id)) or 0)
    stock_reserved=int(db.scalar(select(func.coalesce(func.sum(Inventory.reserved_quantity),0)).where(Inventory.product_id==p.id)) or 0)
    return {'id':p.id,'sku':p.sku,'barcode':p.barcode,'name':p.name,'category_id':p.category_id,'category_name':category.name if category else None,'retailer_name':retailer_tenant.display_name if retailer_tenant else 'Platform catalogue','retailer_slug':retailer_tenant.slug if retailer_tenant else None,'brand':p.brand,'description':p.description,'attributes':p.attributes or {},'delivery_fee':str((p.attributes or {}).get('delivery_fee',0) or 0),'purchase_price':str(p.purchase_price) if p.purchase_price is not None else None,'selling_price':str(p.selling_price),'discount_price':str(p.discount_price) if p.discount_price is not None else None,'currency':p.currency,'hsn_sac':p.hsn_sac,'tax_rate':str(p.tax_rate),'vto_eligible':bool(p.vto_eligible and vto_category_allowed(category)),'cod_enabled':bool(p.cod_enabled),'retailer_id':p.retailer_id,'approved_once':p.status=='approved' or db.scalar(select(func.count(ProductApproval.id)).where(ProductApproval.product_id==p.id,ProductApproval.decision=='approve'))>0,'low_stock_threshold':p.low_stock_threshold,'stock_total':stock_total,'stock_reserved':stock_reserved,'available_stock':max(0,stock_total-stock_reserved),'status':p.status,'is_published':p.is_published,'images':[{'id':i.id,'image_url':i.image_url,'alt_text':i.alt_text,'is_primary':i.is_primary,'sort_order':i.sort_order} for i in imgs],'variants':[{'id':v.id,'sku':v.sku,'barcode':v.barcode,'name':v.name,'attributes':v.attributes or {},'selling_price':str(v.selling_price) if v.selling_price is not None else None,'image_url':v.image_url} for v in variants],'created_at':p.created_at}

@router.get('/categories')
def categories(include_inactive:bool=False,listing_type:str='products',tenant_slug:str|None=None,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if listing_type not in ('products','services'): raise HTTPException(400,'Invalid listing type.')
    query=select(Category).where(Category.listing_type==listing_type)
    if user.role.code == "super_admin" and tenant_slug:
        selected=db.scalar(select(Tenant).where(Tenant.slug==tenant_slug.strip().lower()))
        if not selected: raise HTTPException(404,"Retailer tenant not found.")
        query=query.where(or_(Category.tenant_id==selected.id,Category.tenant_id.is_(None)))
    elif user.role.code != "super_admin":
        tenant=tenant_for_user(db,user)
        query=query.where(or_(Category.tenant_id==tenant.id,Category.tenant_id.is_(None)))
    if include_inactive:
        if user.role.code not in ('admin','super_admin') and not has_permission(db,user,'category.manage'):
            raise HTTPException(403,'Missing permission: category.manage')
    else:
        query=query.where(Category.is_active.is_(True))
    rows=db.scalars(query.order_by(Category.sort_order,Category.name)).all()
    return [{'id':c.id,'name':c.name,'slug':c.slug,'parent_id':c.parent_id,'description':c.description,'sort_order':c.sort_order,'is_active':c.is_active,'tenant_owned':c.tenant_id is not None,'listing_type':c.listing_type or 'products'} for c in rows]

@router.post('/categories')
def create_category(data:CategoryIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'category.manage')
    tenant=tenant_for_user(db,user,required=False) if user.role.code!="super_admin" else None
    category_tenant_id=tenant.id if tenant else None
    if db.scalar(select(Category.id).where(Category.slug==data.slug,Category.tenant_id==category_tenant_id,Category.listing_type==data.listing_type)):
        raise HTTPException(409,'Category slug already exists in this store')
    if data.parent_id:
        parent=db.get(Category,data.parent_id)
        if not parent or parent.listing_type != data.listing_type or parent.tenant_id not in (None,category_tenant_id):
            raise HTTPException(400,'Parent category not found in this store')
    c=Category(**data.model_dump(),tenant_id=category_tenant_id);db.add(c);db.flush();db.add(AuditLog(actor_user_id=user.id,action='category.create',resource_type='category',resource_id=c.id,after_data=data.model_dump(),ip_address=request.client.host if request.client else None));db.commit()
    return {'id':c.id,'name':c.name,'slug':c.slug,'parent_id':c.parent_id}

@router.patch('/categories/{category_id}')
def update_category(category_id:str,data:CategoryIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'category.manage');c=db.get(Category,category_id)
    if not c: raise HTTPException(404,'Category not found')
    if user.role.code!="super_admin":
        tenant=tenant_for_user(db,user)
        if c.tenant_id != tenant.id: raise HTTPException(404,'Category not found')
    if data.listing_type != c.listing_type: raise HTTPException(400,'Category type cannot be changed after creation.')
    if data.parent_id==category_id: raise HTTPException(400,'Category cannot be its own parent')
    if data.parent_id:
        parent=db.get(Category,data.parent_id)
        if not parent or parent.listing_type != c.listing_type or parent.tenant_id not in (None,c.tenant_id):
            raise HTTPException(400,'Parent category not found in this store.')
    if db.scalar(select(Category.id).where(Category.slug==data.slug,Category.id!=category_id,Category.tenant_id==c.tenant_id,Category.listing_type==data.listing_type)): raise HTTPException(409,'Category slug already exists in this store')
    before={'name':c.name,'slug':c.slug,'parent_id':c.parent_id,'is_active':c.is_active}
    for k,v in data.model_dump().items(): setattr(c,k,v)
    db.add(AuditLog(actor_user_id=user.id,action='category.update',resource_type='category',resource_id=c.id,before_data=before,after_data=data.model_dump(),ip_address=request.client.host if request.client else None));db.commit()
    return {'id':c.id,'name':c.name,'slug':c.slug,'parent_id':c.parent_id,'is_active':c.is_active}

@router.delete('/categories/{category_id}')
def delete_category(category_id:str,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'category.manage')
    c=db.get(Category,category_id)
    if not c: raise HTTPException(404,'Category not found')
    if user.role.code!='super_admin':
        tenant=tenant_for_user(db,user)
        if c.tenant_id!=tenant.id: raise HTTPException(404,'Category not found')
    if c.tenant_id is None: raise HTTPException(403,'Shared marketplace categories cannot be deleted by retailers.')
    before={'name':c.name,'slug':c.slug,'is_active':c.is_active}
    c.is_active=False
    db.add(AuditLog(actor_user_id=user.id,action='category.delete',resource_type='category',resource_id=c.id,before_data=before,after_data={'is_active':False},ip_address=request.client.host if request.client else None))
    db.commit()
    return {'id':c.id,'deleted':True,'is_active':False}

@router.get('/products')
def list_products(q:str|None=None,category_id:str|None=None,status:str|None=None,brand:str|None=None,min_price:Decimal|None=None,max_price:Decimal|None=None,stock:str|None=None,branch_id:str|None=None,created_from:date|None=None,created_to:date|None=None,page:int=1,page_size:int=20,user:User=Depends(current_user),db:Session=Depends(get_db)):
    page=max(1,page);page_size=min(100,max(1,page_size));query=select(Product).where(Product.is_archived.is_(False))
    if user.role.code != "super_admin":
        tenant=tenant_for_user(db,user)
        query=query.where(Product.tenant_id==tenant.id)
    if user.role.code=='customer':
        query=query.where(Product.is_published.is_(True),Product.status=='approved')
    if q:
        term=q.strip()
        if term:
            variant_match=exists(select(ProductVariant.id).where(
                ProductVariant.product_id==Product.id,
                or_(ProductVariant.sku.ilike(f'%{term}%'),ProductVariant.barcode.ilike(f'%{term}%'),ProductVariant.name.ilike(f'%{term}%'))
            ))
            category_match=exists(select(Category.id).where(Category.id==Product.category_id,Category.name.ilike(f'%{term}%')))
            query=query.where(or_(Product.name.ilike(f'%{term}%'),Product.sku.ilike(f'%{term}%'),
                                  Product.barcode.ilike(f'%{term}%'),Product.brand.ilike(f'%{term}%'),
                                  Product.description.ilike(f'%{term}%'),category_match,
                                  Product.id==term,variant_match))
    if category_id: query=query.where(Product.category_id==category_id)
    if status and user.role.code!='customer': query=query.where(Product.status==status)
    if brand: query=query.where(Product.brand.ilike(f'%{brand}%'))
    if min_price is not None: query=query.where(Product.selling_price>=min_price)
    if max_price is not None: query=query.where(Product.selling_price<=max_price)
    if created_from and created_to and created_from > created_to: raise HTTPException(400,'created_from must be on or before created_to')
    if created_from: query=query.where(Product.created_at>=datetime.combine(created_from,time.min,tzinfo=timezone.utc))
    if created_to: query=query.where(Product.created_at<datetime.combine(created_to+timedelta(days=1),time.min,tzinfo=timezone.utc))
    scope=allowed_branch_ids(db,user)
    if branch_id and scope is not None and branch_id not in scope: raise HTTPException(403,'Branch access denied')
    if stock or branch_id:
        bid=branch_id or (scope[0] if scope else None)
        if bid:
            sub=select(Inventory.product_id).where(Inventory.branch_id==bid)
            if stock=='in_stock': sub=sub.where(Inventory.quantity-Inventory.reserved_quantity>0)
            elif stock=='out_of_stock': sub=sub.where(Inventory.quantity-Inventory.reserved_quantity<=0)
            query=query.where(Product.id.in_(sub))
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows=db.scalars(query.order_by(Product.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
    return {'items':[product_dict(p,db) for p in rows],'page':page,'page_size':page_size,'total':total,'pages':(total+page_size-1)//page_size}

@router.put('/inventory/set-quantity')
def set_stock_quantity(data:dict,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'inventory.update')
    product_id=str(data.get('product_id') or '')
    branch_id=data.get('branch_id') or None
    variant_id=data.get('variant_id') or None
    if not product_id:
        raise HTTPException(400,'Product is required')
    if branch_id:
        scope=allowed_branch_ids(db,user)
        if scope is not None and branch_id not in scope:
            raise HTTPException(403,'Branch access denied')
        check_branch_access(db,user,branch_id)
    product=db.get(Product,product_id)
    if not product or product.is_archived:
        raise HTTPException(404,'Product not found')
    require_product_owner(product,user,db)
    if branch_id:
        branch=db.get(Branch,branch_id)
        tenant=tenant_for_user(db,user,required=False) if user.role.code!="super_admin" else db.get(Tenant,product.tenant_id) if product.tenant_id else None
        if tenant and branch and branch.tenant_id!=tenant.id:
            raise HTTPException(400,'Stock branch must belong to the product retailer.')
        if not tenant and branch and product.tenant_id is None and product.retailer_id and branch.retailer_id!=product.retailer_id:
            raise HTTPException(400,'Stock branch does not belong to this product retailer.')
    if variant_id:
        variant=db.get(ProductVariant,variant_id)
        if not variant or variant.product_id!=product.id:
            raise HTTPException(400,'Variant does not belong to product')
    inventory=db.scalar(select(Inventory).where(
        Inventory.product_id==product.id,
        Inventory.variant_id==variant_id,
        Inventory.branch_id==branch_id
    ).with_for_update())
    if not inventory:
        inventory=Inventory(product_id=product.id,variant_id=variant_id,branch_id=branch_id,quantity=0,reserved_quantity=0)
        db.add(inventory)
        db.flush()
    try:
        available_quantity=int(data.get('available_quantity'))
    except (TypeError,ValueError):
        raise HTTPException(400,'Available stock must be a whole number')
    if available_quantity<0:
        raise HTTPException(400,'Available stock cannot be negative')
    # Preserve already reserved units and set the unreserved quantity requested by the retailer.
    quantity=inventory.reserved_quantity+available_quantity
    previous_quantity=inventory.quantity
    delta=quantity-previous_quantity
    if delta:
        inventory.quantity=quantity
        movement=StockMovement(product_id=product.id,variant_id=variant_id,branch_id=branch_id,
            movement_type='opening' if previous_quantity==0 else 'adjustment',
            quantity_delta=delta,balance_after=quantity,reason=str(data.get('reason') or 'Stock quantity set from product dashboard'),
            actor_user_id=user.id)
        db.add(movement)
        db.add(AuditLog(actor_user_id=user.id,action='inventory.set_quantity',resource_type='inventory',
            resource_id=inventory.id,after_data={'available_quantity':available_quantity,'on_hand':quantity,'delta':delta,'branch_id':branch_id},
            ip_address=request.client.host if request.client else None))
    db.commit()
    return {'inventory_id':inventory.id,'quantity':inventory.quantity,
            'reserved_quantity':inventory.reserved_quantity,'available':inventory.quantity-inventory.reserved_quantity}

@router.post('/products')
def create_product(data:ProductIn,request:Request,retailer_email:str|None=None,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.create')
    sku=data.sku.strip()
    barcode=(data.barcode or '').strip() or None
    tenant=tenant_for_user(db,user,required=False) if user.role.code!="super_admin" else None
    if retailer_email:
        if user.role.code!="super_admin": raise HTTPException(403,"Only Super Admin can assign catalogue items by retailer email.")
        owner=db.scalar(select(User).where(func.lower(User.email)==retailer_email.strip().lower()))
        tenant=db.scalar(select(Tenant).where(Tenant.owner_user_id==owner.id)) if owner else None
        if not owner or not tenant: raise HTTPException(404,"No retailer tenant was found for that email address.")
        if tenant.status!="active" or not tenant.account_enabled or tenant.deleted_at: raise HTTPException(409,"This retailer account is not active.")
    tenant_id=tenant.id if tenant else None
    if user.role.code != "super_admin":
        require_product_subscription(db, tenant)
    validate_unique_sku(db,sku,tenant_id=tenant_id)
    validate_unique_barcode(db,barcode,tenant_id=tenant_id)
    if data.category_id:
        category=db.get(Category,data.category_id)
        tenant=tenant_for_user(db,user,required=False) if user.role.code!="super_admin" else None
        if not category or (tenant and category.tenant_id not in (None,tenant.id)):
            raise HTTPException(400,'Category not found in this store')
    if data.vto_eligible:
        require_retailer_tryon_activation(user,db,tenant.id if tenant else None)
        if not vto_category_allowed(category if data.category_id else None):
            raise HTTPException(400,'Virtual Try-On can be enabled for product listings only.')
    if data.initial_stock>0:
        check_branch_access(db,user,data.branch_id)
        if tenant and data.branch_id:
            branch=db.get(Branch,data.branch_id)
            if not branch or branch.tenant_id!=tenant.id: raise HTTPException(400,'Opening stock branch must belong to the selected retailer.')
    values=data.model_dump(exclude={'initial_stock','branch_id'})
    values['attributes'] = validate_product_delivery_fee(values.get('attributes'))
    if data.category_id:
        selected_category=db.get(Category,data.category_id)
        if not selected_category or selected_category.listing_type != 'products':
            raise HTTPException(400,'Choose a product category.')
    values['sku']=sku; values['barcode']=barcode
    values['retailer_id']=tenant.owner_user_id if tenant else retailer_owner_id(user,db)
    values['tenant_id']=tenant.id if tenant else None
    initial_status, is_published = initial_product_publication(user)
    p=Product(**values,status=initial_status,is_published=is_published,created_by=user.id,updated_by=user.id);db.add(p);db.flush()
    if is_published:
        db.add(ProductApproval(
            product_id=p.id,
            actor_user_id=user.id,
            decision='approve',
            reason='Automatically approved on creation by showroom administrator',
        ))
    if data.initial_stock>0:
        set_initial_stock(db,user,p,data.branch_id,data.initial_stock,reason='Opening stock entered during product creation')
    db.add(AuditLog(actor_user_id=user.id,action='product.create',resource_type='product',resource_id=p.id,after_data={'sku':p.sku,'name':p.name,'status':p.status,'is_published':p.is_published,'initial_stock':data.initial_stock,'branch_id':data.branch_id},ip_address=request.client.host if request.client else None));db.commit();db.refresh(p)
    return product_dict(p,db)

@router.post('/products/bulk-archive')
def bulk_archive_products(data:dict,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.edit')
    ids=data.get('product_ids') or []
    if not isinstance(ids,list) or not ids or len(ids)>500:
        raise HTTPException(400,'Select between 1 and 500 products to archive')
    ids=list(dict.fromkeys(str(x) for x in ids if x))
    query=select(Product).where(Product.id.in_(ids),Product.is_archived.is_(False))
    if user.role.code!="super_admin":
        tenant=tenant_for_user(db,user)
        query=query.where(Product.tenant_id==tenant.id)
    rows=db.scalars(query.with_for_update()).all()
    if not rows: raise HTTPException(404,'No active products found for the selected IDs')
    if len(rows)!=len(ids): raise HTTPException(400,'One or more selected products are missing or already archived; refresh the catalogue and try again')
    now=datetime.now(timezone.utc)
    for p in rows:
        before={'sku':p.sku,'name':p.name,'status':p.status,'is_published':p.is_published}
        p.is_archived=True; p.is_published=False; p.status='archived'; p.updated_by=user.id; p.updated_at=now
        db.add(AuditLog(actor_user_id=user.id,action='product.bulk_archive',resource_type='product',resource_id=p.id,before_data=before,after_data={'status':'archived','is_archived':True},reason='Bulk catalogue cleanup',ip_address=request.client.host if request.client else None))
    db.commit()
    return {'ok':True,'archived_count':len(rows),'product_ids':[p.id for p in rows],'message':f'{len(rows)} product(s) archived. Historical order records are retained.'}

@router.get('/products/{product_id}')
def get_product(product_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
    p=db.get(Product,product_id)
    if not p or p.is_archived: raise HTTPException(404,'Product not found')
    if user.role.code=='customer' and (not p.is_published or p.status!='approved'): raise HTTPException(404,'Product not found')
    require_product_owner(p,user,db,allow_shared_read=True)
    return product_dict(p,db)

@router.put('/products/{product_id}')
def update_product(product_id:str,data:ProductCreateIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.edit');p=db.get(Product,product_id)
    if not p or p.is_archived: raise HTTPException(404,'Product not found')
    require_product_owner(p,user,db)
    sku=data.sku.strip()
    barcode=(data.barcode or '').strip() or None
    validate_unique_sku(db,sku,tenant_id=p.tenant_id,product_id=p.id)
    validate_unique_barcode(db,barcode,tenant_id=p.tenant_id,product_id=p.id)
    category=db.get(Category,data.category_id) if data.category_id else None
    if data.category_id and (not category or category.listing_type!='products' or (user.role.code!="super_admin" and category.tenant_id not in (None,p.tenant_id))):
        raise HTTPException(400,'Category not found in this store')
    if data.vto_eligible:
        require_retailer_tryon_activation(user,db,p.tenant_id)
        if not vto_category_allowed(category):
            raise HTTPException(400,'Virtual Try-On can be enabled for product listings only.')
    if data.initial_stock>0:
        check_branch_access(db,user,data.branch_id)
    before={'sku':p.sku,'name':p.name,'selling_price':str(p.selling_price),'status':p.status}
    values=data.model_dump(exclude={'initial_stock','branch_id'})
    values['attributes'] = validate_product_delivery_fee(values.get('attributes'))
    values['sku']=sku; values['barcode']=barcode
    for k,v in values.items(): setattr(p,k,v)
    if data.initial_stock>0:
        set_initial_stock(db,user,p,data.branch_id,data.initial_stock,reason='Opening stock entered during product update')
    # Once approved, ordinary retailer edits update the listing without sending it
    # back through approval. Pending/rejected listings remain unpublished.
    if p.status == 'rejected':
        p.status='pending_approval'
        p.is_published=False
    p.updated_by=user.id
    db.add(AuditLog(actor_user_id=user.id,action='product.update',resource_type='product',resource_id=p.id,before_data=before,after_data={'sku':p.sku,'name':p.name},ip_address=request.client.host if request.client else None));db.commit();db.refresh(p)
    return product_dict(p,db)

@router.delete('/products/{product_id}')
def archive_product(product_id:str,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.edit');p=db.get(Product,product_id)
    if not p: raise HTTPException(404,'Product not found')
    require_product_owner(p,user,db)
    p.is_archived=True;p.is_published=False;p.status='archived'
    db.add(AuditLog(actor_user_id=user.id,action='product.archive',resource_type='product',resource_id=p.id,ip_address=request.client.host if request.client else None));db.commit();return {'ok':True}

@router.post('/products/{product_id}/variants')
def add_variant(product_id:str,data:VariantIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_product_media(user,db);p=db.get(Product,product_id)
    if not p or p.is_archived: raise HTTPException(404,'Active product not found')
    require_product_owner(p,user,db)
    sku=data.sku.strip()
    if not sku: raise HTTPException(400,'Variant SKU is required')
    validate_unique_sku(db,sku,tenant_id=p.tenant_id)
    barcode=(data.barcode or '').strip() or None
    validate_unique_barcode(db,barcode,tenant_id=p.tenant_id)
    values=data.model_dump(); values['sku']=sku; values['barcode']=barcode; values['name']=data.name.strip()
    v=ProductVariant(product_id=product_id,tenant_id=p.tenant_id,**values);db.add(v);db.commit();db.refresh(v);return {'id':v.id,'sku':v.sku,'barcode':v.barcode,'name':v.name,'attributes':v.attributes,'selling_price':str(v.selling_price) if v.selling_price is not None else None,'image_url':v.image_url}

@router.patch('/products/{product_id}/variants/{variant_id}')
def update_product_variant(product_id:str,variant_id:str,data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_product_media(user,db)
    product=db.get(Product,product_id)
    variant=db.get(ProductVariant,variant_id)
    if not product or product.is_archived or not variant or variant.product_id!=product.id:
        raise HTTPException(404,'Product variant not found')
    require_product_owner(product,user,db)
    if set(data)!={'attributes'} or not isinstance(data.get('attributes'),dict):
        raise HTTPException(400,'Only variant attributes can be updated here')
    attributes=dict(data['attributes'])
    measurements=attributes.get('garment_measurements')
    if measurements is not None:
        if not isinstance(measurements,dict) or str(measurements.get('unit') or 'cm') not in ('cm','in'):
            raise HTTPException(400,'Invalid garment measurement unit')
        clean={'unit':str(measurements.get('unit') or 'cm')}
        allowed={'chest','waist','hip','garment_length','sleeve_length','sleeve_circumference','trouser_length','thigh_width','leg_opening'}
        if set(measurements)-allowed-{'unit'}:
            raise HTTPException(400,'Unsupported garment measurement field')
        for key,value in measurements.items():
            if key=='unit' or value in (None,''): continue
            try: number=float(value)
            except (TypeError,ValueError): raise HTTPException(400,'Enter valid numeric garment measurements')
            if not 0<number<=500: raise HTTPException(400,'Garment measurements must be greater than 0 and at most 500')
            clean[key]=round(number,2)
        attributes['garment_measurements']=clean
    variant.attributes=attributes
    db.commit()
    db.refresh(variant)
    return {'id':variant.id,'attributes':variant.attributes}


@router.post('/products/{product_id}/images')
def add_image(product_id:str,data:ImageIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_product_media(user,db);p=db.get(Product,product_id)
    if not p: raise HTTPException(404,'Product not found')
    require_product_owner(p,user,db)
    existing=db.scalars(select(ProductImage).where(ProductImage.product_id==p.id)).all()
    if len(existing)>=5:
        raise HTTPException(400,'A product can have a maximum of 5 images. Remove an existing image before adding another.')
    if data.is_primary:
        for img in existing: img.is_primary=False
    img=ProductImage(product_id=p.id,**data.model_dump());db.add(img);db.commit();db.refresh(img);return {'id':img.id,'image_url':img.image_url,'is_primary':img.is_primary}

@router.get('/media/products/{filename}', include_in_schema=False)
def serve_product_image(filename:str):
    # Filenames are generated UUIDs; never allow directory traversal.
    if Path(filename).name!=filename or Path(filename).suffix.lower() not in {'.jpg','.png','.webp'}:
        raise HTTPException(404,'Product image not found')
    root=PRODUCT_UPLOADS.resolve()
    image_path=(root/filename).resolve()
    if image_path.parent!=root or not image_path.is_file():
        raise HTTPException(404,'Product image not found')
    return FileResponse(
        path=image_path,
        filename=filename,
        content_disposition_type='inline',
        headers={
            'Cache-Control':'public, max-age=31536000, immutable',
            'X-Content-Type-Options':'nosniff',
        },
    )


@router.post('/products/images/upload')
async def upload_product_image(file:UploadFile=File(...),user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_product_media(user,db)
    if file.content_type not in {'image/jpeg','image/png','image/webp'}:
        raise HTTPException(415,'Only JPG, PNG and WEBP images are allowed')
    from app.services.image_optimizer import optimise_marketplace_image
    original=await file.read()
    optimized,width,height=optimise_marketplace_image(original)
    base=PRODUCT_UPLOADS;base.mkdir(parents=True,exist_ok=True)
    name=f'{uuid.uuid4().hex}.webp';(base/name).write_bytes(optimized)
    return {'image_url':f'/uploads/products/{name}','filename':name,'size':len(optimized),
            'original_size':len(original),'width':width,'height':height,'format':'webp'}

@router.post('/products/{product_id}/approval')
def decide_product(product_id:str,data:ApprovalIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.approve');p=db.get(Product,product_id)
    if not p: raise HTTPException(404,'Product not found')
    require_product_owner(p,user,db)
    if data.decision=='reject' and not (data.reason or '').strip(): raise HTTPException(400,'Rejection reason is required')
    if data.decision=='approve' and data.initial_stock is not None and data.initial_stock>0:
        set_initial_stock(db,user,p,data.branch_id,data.initial_stock,reason='Stock confirmed during product approval')
    p.status='approved' if data.decision=='approve' else 'rejected';p.is_published=data.decision=='approve';p.updated_by=user.id
    db.add(ProductApproval(product_id=p.id,actor_user_id=user.id,decision=data.decision,reason=data.reason))
    db.add(AuditLog(actor_user_id=user.id,action=f'product.{data.decision}',resource_type='product',resource_id=p.id,after_data={'status':p.status,'reason':data.reason,'initial_stock':data.initial_stock,'branch_id':data.branch_id},ip_address=request.client.host if request.client else None));db.commit()
    return {'id':p.id,'status':p.status,'is_published':p.is_published}

@router.get('/inventory')
def list_inventory(branch_id:str|None=None,q:str|None=None,page:int=1,page_size:int=50,user:User=Depends(current_user),db:Session=Depends(get_db)):
    scope=allowed_branch_ids(db,user);query=select(Inventory,Product).join(Product,Inventory.product_id==Product.id)
    if user.role.code != "super_admin":
        tenant=tenant_for_user(db,user)
        query=query.where(or_(
            Product.tenant_id==tenant.id,
            and_(Product.tenant_id.is_(None),or_(
                Product.retailer_id==tenant.owner_user_id,
                Product.created_by==tenant.owner_user_id,
            )),
        ))
        if scope:
            query=query.where(or_(Inventory.branch_id.in_(scope),Inventory.branch_id.is_(None)))
    if branch_id:
        if scope is not None and scope and branch_id not in scope: raise HTTPException(403,'Branch access denied')
        if user.role.code != 'super_admin': check_branch_access(db,user,branch_id)
        query=query.where(Inventory.branch_id==branch_id)
    if q: query=query.where(or_(Product.name.ilike(f'%{q}%'),Product.sku.ilike(f'%{q}%')))
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows=db.execute(query.order_by(Product.name).offset((max(page,1)-1)*min(max(page_size,1),100)).limit(min(max(page_size,1),100))).all()
    return {'items':[{'id':i.id,'product_id':p.id,'sku':p.sku,'product_name':p.name,'branch_id':i.branch_id,'variant_id':i.variant_id,'quantity':i.quantity,'reserved_quantity':i.reserved_quantity,'available':i.quantity-i.reserved_quantity,'low_stock':i.quantity-i.reserved_quantity<=p.low_stock_threshold} for i,p in rows],'total':total}

@router.post('/inventory/adjustments')
def adjust_stock(data:StockAdjustmentIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'inventory.update');scope=allowed_branch_ids(db,user)
    if data.branch_id:
        if scope is not None and data.branch_id not in scope: raise HTTPException(403,'Branch access denied')
        check_branch_access(db,user,data.branch_id)
    p=db.get(Product,data.product_id)
    if not p or p.is_archived: raise HTTPException(404,'Product not found')
    require_product_owner(p,user,db)
    if data.variant_id:
        v=db.get(ProductVariant,data.variant_id)
        if not v or v.product_id!=p.id: raise HTTPException(400,'Variant does not belong to product')
    if data.quantity_delta==0: raise HTTPException(400,'Quantity change cannot be zero')
    inv=db.scalar(select(Inventory).where(Inventory.product_id==p.id,Inventory.variant_id==data.variant_id,Inventory.branch_id==data.branch_id).with_for_update())
    if not inv: inv=Inventory(product_id=p.id,variant_id=data.variant_id,branch_id=data.branch_id,quantity=0,reserved_quantity=0);db.add(inv);db.flush()
    new_qty=inv.quantity+data.quantity_delta
    if new_qty<inv.reserved_quantity: raise HTTPException(409,'Adjustment would reduce stock below reserved quantity')
    inv.quantity=new_qty
    movement=StockMovement(product_id=p.id,variant_id=data.variant_id,branch_id=data.branch_id,movement_type=data.movement_type,quantity_delta=data.quantity_delta,balance_after=new_qty,reference=data.reference,reason=data.reason,actor_user_id=user.id)
    db.add(movement);db.add(AuditLog(actor_user_id=user.id,action='inventory.adjust',resource_type='inventory',resource_id=inv.id,after_data={'delta':data.quantity_delta,'balance':new_qty,'branch_id':data.branch_id},ip_address=request.client.host if request.client else None));db.commit()
    return {'inventory_id':inv.id,'quantity':new_qty,'available':new_qty-inv.reserved_quantity,'movement_id':movement.id}

@router.get('/inventory/movements')
def stock_movements(branch_id:str|None=None,product_id:str|None=None,page:int=1,page_size:int=50,user:User=Depends(current_user),db:Session=Depends(get_db)):
    scope=allowed_branch_ids(db,user);q=select(StockMovement)
    # Stock movement history follows the shared showroom catalogue.
    if scope is not None:q=q.where(or_(StockMovement.branch_id.in_(scope),StockMovement.branch_id.is_(None)))
    if branch_id:
        if scope is not None and branch_id not in scope: raise HTTPException(403,'Branch access denied')
        q=q.where(StockMovement.branch_id==branch_id)
    if product_id:q=q.where(StockMovement.product_id==product_id)
    rows=db.scalars(q.order_by(StockMovement.created_at.desc()).offset((max(1,page)-1)*min(100,max(1,page_size))).limit(min(100,max(1,page_size)))).all()
    return [{'id':m.id,'product_id':m.product_id,'variant_id':m.variant_id,'branch_id':m.branch_id,'movement_type':m.movement_type,'quantity_delta':m.quantity_delta,'balance_after':m.balance_after,'reference':m.reference,'reason':m.reason,'created_at':m.created_at} for m in rows]
