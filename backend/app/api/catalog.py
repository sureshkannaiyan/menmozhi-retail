from datetime import datetime, timezone, date, time, timedelta
from decimal import Decimal
from pathlib import Path
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from sqlalchemy import select, or_, func, exists
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.config import settings
from app.models import User, Branch, UserBranchAccess, AuditLog
from app.models.catalog import Category, Product, ProductVariant, ProductImage, ProductApproval, Inventory, StockMovement
from app.schemas.catalog import CategoryIn, ProductIn, ProductCreateIn, VariantIn, ImageIn, StockAdjustmentIn, ApprovalIn
from app.api.deps import current_user, has_permission, allowed_branch_ids
from app.core.storage import PRODUCT_UPLOADS

router=APIRouter()

def require(user, db, permission):
    if user.role.code not in ('admin','super_admin') and not has_permission(db,user,permission):
        raise HTTPException(403, f'Missing permission: {permission}')

def require_product_media(user, db):
    if user.role.code not in ('admin','super_admin') and not (has_permission(db,user,'product.edit') or has_permission(db,user,'product.create')):
        raise HTTPException(403, 'Missing permission: product.edit or product.create')

def retailer_owner_id(user):
    if user.role.code == "super_admin":
        return None
    return (
        getattr(user,"retailer_id",None)
        or (user.id if user.role.code=="admin" else None)
        # Older staff accounts may have only the parent link to their retailer.
        or getattr(user,"parent_user_id",None)
    )

def require_product_owner(product,user,*,allow_shared_read=False):
    if user.role.code == "super_admin":
        return
    if user.role.code == "customer" and product.status=="approved" and product.is_published:
        return
    owner=retailer_owner_id(user)
    if product.retailer_id == owner and owner:
        return
    if allow_shared_read and product.retailer_id is None:
        return
    raise HTTPException(404,"Product not found")

def validate_unique_sku(db, sku, *, product_id=None, variant_id=None):
    product_q=select(Product).where(Product.sku==sku)
    variant_q=select(ProductVariant).where(ProductVariant.sku==sku)
    if product_id: product_q=product_q.where(Product.id!=product_id)
    if variant_id: variant_q=variant_q.where(ProductVariant.id!=variant_id)
    if db.scalar(product_q) or db.scalar(variant_q):
        raise HTTPException(409, 'SKU already exists')

def validate_unique_barcode(db, barcode, *, product_id=None, variant_id=None):
    if not barcode:
        return
    product_q=select(Product).where(Product.barcode==barcode)
    variant_q=select(ProductVariant).where(ProductVariant.barcode==barcode)
    if product_id: product_q=product_q.where(Product.id!=product_id)
    if variant_id: variant_q=variant_q.where(ProductVariant.id!=variant_id)
    if db.scalar(product_q) or db.scalar(variant_q):
        raise HTTPException(409, 'Barcode already exists')

def check_branch_access(db, user, branch_id):
    if not branch_id:
        return
    branch=db.get(Branch, branch_id)
    if not branch or not branch.is_active:
        raise HTTPException(400, 'Selected branch is not active or does not exist')
    scope=allowed_branch_ids(db,user)
    if scope is not None and branch_id not in scope:
        raise HTTPException(403, 'Branch access denied')
    if user.role.code == "admin" and branch.retailer_id not in (retailer_owner_id(user), None):
        raise HTTPException(403, "Branch belongs to another retailer")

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
    parent_category=db.get(Category,category.parent_id) if category and category.parent_id else None
    category_path=f'{parent_category.name} > {category.name}' if parent_category and category else (category.name if category else None)
    stock_total=int(db.scalar(select(func.coalesce(func.sum(Inventory.quantity),0)).where(Inventory.product_id==p.id)) or 0)
    stock_reserved=int(db.scalar(select(func.coalesce(func.sum(Inventory.reserved_quantity),0)).where(Inventory.product_id==p.id)) or 0)
    return {'id':p.id,'sku':p.sku,'barcode':p.barcode,'name':p.name,'category_id':p.category_id,'category_name':category.name if category else None,'category_parent_name':parent_category.name if parent_category else None,'category_path':category_path,'brand':p.brand,'description':p.description,'attributes':p.attributes or {},'purchase_price':str(p.purchase_price) if p.purchase_price is not None else None,'selling_price':str(p.selling_price),'discount_price':str(p.discount_price) if p.discount_price is not None else None,'currency':p.currency,'hsn_sac':p.hsn_sac,'tax_rate':str(p.tax_rate),'vto_eligible':p.vto_eligible,'cod_enabled':bool(p.cod_enabled),'retailer_id':p.retailer_id,'approved_once':p.status=='approved' or db.scalar(select(func.count(ProductApproval.id)).where(ProductApproval.product_id==p.id,ProductApproval.decision=='approve'))>0,'low_stock_threshold':p.low_stock_threshold,'stock_total':stock_total,'stock_reserved':stock_reserved,'available_stock':max(0,stock_total-stock_reserved),'status':p.status,'is_published':p.is_published,'images':[{'id':i.id,'image_url':i.image_url,'alt_text':i.alt_text,'is_primary':i.is_primary,'sort_order':i.sort_order} for i in imgs],'variants':[{'id':v.id,'sku':v.sku,'barcode':v.barcode,'name':v.name,'attributes':v.attributes or {},'selling_price':str(v.selling_price) if v.selling_price is not None else None,'image_url':v.image_url} for v in variants],'created_at':p.created_at}

@router.get('/categories')
def categories(include_inactive:bool=False,user:User=Depends(current_user),db:Session=Depends(get_db)):
    query=select(Category)
    if include_inactive:
        if user.role.code not in ('admin','super_admin') and not has_permission(db,user,'category.manage'):
            raise HTTPException(403,'Missing permission: category.manage')
    else:
        query=query.where(Category.is_active.is_(True))
    rows=db.scalars(query.order_by(Category.sort_order,Category.name)).all()
    parents={r.id:r for r in rows}
    return [{'id':c.id,'name':c.name,'slug':c.slug,'parent_id':c.parent_id,'parent_name':parents[c.parent_id].name if c.parent_id in parents else None,'description':c.description,'sort_order':c.sort_order,'is_active':c.is_active} for c in rows]

@router.post('/categories')
def create_category(data:CategoryIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'category.manage')
    if db.scalar(select(Category).where(Category.slug==data.slug)): raise HTTPException(409,'Category slug already exists')
    if data.parent_id:
        parent=db.get(Category,data.parent_id)
        if not parent: raise HTTPException(400,'Parent category not found')
        if parent.parent_id is not None: raise HTTPException(400,'Subcategories can only be nested one level below a main category')
    c=Category(**data.model_dump());db.add(c);db.flush();db.add(AuditLog(actor_user_id=user.id,action='category.create',resource_type='category',resource_id=c.id,after_data=data.model_dump(),ip_address=request.client.host if request.client else None));db.commit()
    return {'id':c.id,'name':c.name,'slug':c.slug,'parent_id':c.parent_id}

@router.patch('/categories/{category_id}')
def update_category(category_id:str,data:CategoryIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'category.manage');c=db.get(Category,category_id)
    if not c: raise HTTPException(404,'Category not found')
    if data.parent_id==category_id: raise HTTPException(400,'Category cannot be its own parent')
    if data.parent_id and db.scalar(select(Category.id).where(Category.parent_id==category_id)):
        raise HTTPException(400,'A main category with subcategories cannot itself become a subcategory')
    if data.parent_id:
        parent=db.get(Category,data.parent_id)
        if not parent: raise HTTPException(400,'Parent category not found')
        if parent.parent_id is not None: raise HTTPException(400,'Subcategories can only be nested one level below a main category')
    if db.scalar(select(Category).where(Category.slug==data.slug,Category.id!=category_id)): raise HTTPException(409,'Category slug already exists')
    before={'name':c.name,'slug':c.slug,'parent_id':c.parent_id,'is_active':c.is_active}
    for k,v in data.model_dump().items(): setattr(c,k,v)
    db.add(AuditLog(actor_user_id=user.id,action='category.update',resource_type='category',resource_id=c.id,before_data=before,after_data=data.model_dump(),ip_address=request.client.host if request.client else None));db.commit()
    return {'id':c.id,'name':c.name,'slug':c.slug,'parent_id':c.parent_id,'is_active':c.is_active}

@router.get('/products')
def list_products(q:str|None=None,category_id:str|None=None,status:str|None=None,brand:str|None=None,min_price:Decimal|None=None,max_price:Decimal|None=None,stock:str|None=None,branch_id:str|None=None,created_from:date|None=None,created_to:date|None=None,page:int=1,page_size:int=20,user:User=Depends(current_user),db:Session=Depends(get_db)):
    page=max(1,page);page_size=min(100,max(1,page_size));query=select(Product).where(Product.is_archived.is_(False))
    if user.role.code=='customer':
        query=query.where(Product.is_published.is_(True),Product.status=='approved')
    elif user.role.code != 'super_admin':
        tenant_id=retailer_owner_id(user)
        if tenant_id:
            query=query.where(or_(Product.retailer_id==tenant_id,Product.retailer_id.is_(None)))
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
    if category_id:
        child_ids=select(Category.id).where(Category.parent_id==category_id)
        query=query.where(or_(Product.category_id==category_id,Product.category_id.in_(child_ids)))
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
    require_product_owner(product,user)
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
def create_product(data:ProductIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.create')
    sku=data.sku.strip()
    barcode=(data.barcode or '').strip() or None
    validate_unique_sku(db,sku)
    validate_unique_barcode(db,barcode)
    if data.category_id and not db.get(Category,data.category_id): raise HTTPException(400,'Category not found')
    if data.initial_stock>0:
        check_branch_access(db,user,data.branch_id)
    values=data.model_dump(exclude={'initial_stock','branch_id'})
    values['sku']=sku; values['barcode']=barcode
    values['retailer_id']=retailer_owner_id(user)
    p=Product(**values,status='pending_approval',is_published=False,created_by=user.id,updated_by=user.id);db.add(p);db.flush()
    if data.initial_stock>0:
        set_initial_stock(db,user,p,data.branch_id,data.initial_stock,reason='Opening stock entered during product creation')
    db.add(AuditLog(actor_user_id=user.id,action='product.create',resource_type='product',resource_id=p.id,after_data={'sku':p.sku,'name':p.name,'initial_stock':data.initial_stock,'branch_id':data.branch_id},ip_address=request.client.host if request.client else None));db.commit();db.refresh(p)
    return product_dict(p,db)

@router.post('/products/bulk-archive')
def bulk_archive_products(data:dict,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.edit')
    ids=data.get('product_ids') or []
    if not isinstance(ids,list) or not ids or len(ids)>500:
        raise HTTPException(400,'Select between 1 and 500 products to archive')
    ids=list(dict.fromkeys(str(x) for x in ids if x))
    rows=db.scalars(select(Product).where(Product.id.in_(ids),Product.is_archived.is_(False)).with_for_update()).all()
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
    require_product_owner(p,user,allow_shared_read=True)
    return product_dict(p,db)

@router.put('/products/{product_id}')
def update_product(product_id:str,data:ProductCreateIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.edit');p=db.get(Product,product_id)
    if not p or p.is_archived: raise HTTPException(404,'Product not found')
    require_product_owner(p,user)
    sku=data.sku.strip()
    barcode=(data.barcode or '').strip() or None
    validate_unique_sku(db,sku,product_id=p.id)
    validate_unique_barcode(db,barcode,product_id=p.id)
    if data.category_id and not db.get(Category,data.category_id): raise HTTPException(400,'Category not found')
    if data.initial_stock>0:
        check_branch_access(db,user,data.branch_id)
    before={'sku':p.sku,'name':p.name,'selling_price':str(p.selling_price),'status':p.status}
    values=data.model_dump(exclude={'initial_stock','branch_id'})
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
    require_product_owner(p,user)
    p.is_archived=True;p.is_published=False;p.status='archived'
    db.add(AuditLog(actor_user_id=user.id,action='product.archive',resource_type='product',resource_id=p.id,ip_address=request.client.host if request.client else None));db.commit();return {'ok':True}

@router.post('/products/{product_id}/variants')
def add_variant(product_id:str,data:VariantIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_product_media(user,db);p=db.get(Product,product_id)
    if not p or p.is_archived: raise HTTPException(404,'Active product not found')
    require_product_owner(p,user)
    sku=data.sku.strip()
    if not sku: raise HTTPException(400,'Variant SKU is required')
    validate_unique_sku(db,sku)
    barcode=(data.barcode or '').strip() or None
    validate_unique_barcode(db,barcode)
    values=data.model_dump(); values['sku']=sku; values['barcode']=barcode; values['name']=data.name.strip()
    v=ProductVariant(product_id=product_id,**values);db.add(v);db.commit();db.refresh(v);return {'id':v.id,'sku':v.sku,'barcode':v.barcode,'name':v.name,'attributes':v.attributes,'selling_price':str(v.selling_price) if v.selling_price is not None else None,'image_url':v.image_url}

@router.post('/products/{product_id}/images')
def add_image(product_id:str,data:ImageIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_product_media(user,db);p=db.get(Product,product_id)
    if not p: raise HTTPException(404,'Product not found')
    require_product_owner(p,user)
    if data.is_primary:
        for img in db.scalars(select(ProductImage).where(ProductImage.product_id==p.id)).all(): img.is_primary=False
    img=ProductImage(product_id=p.id,**data.model_dump());db.add(img);db.commit();db.refresh(img);return {'id':img.id,'image_url':img.image_url,'is_primary':img.is_primary}

@router.post('/products/images/upload')
async def upload_product_image(file:UploadFile=File(...),user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_product_media(user,db)
    allowed={'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}
    if file.content_type not in allowed: raise HTTPException(415,'Only JPG, PNG and WEBP images are allowed')
    content=await file.read()
    max_bytes=12*1024*1024
    if len(content)>max_bytes: raise HTTPException(413,'Image exceeds 12 MB limit')
    from PIL import Image
    import io
    try:
        im=Image.open(io.BytesIO(content));im.verify()
    except Exception: raise HTTPException(400,'Invalid image file')
    base=PRODUCT_UPLOADS;base.mkdir(parents=True,exist_ok=True)
    name=f'{uuid.uuid4().hex}.{allowed[file.content_type]}';(base/name).write_bytes(content)
    return {'image_url':f'/uploads/products/{name}','filename':name,'size':len(content)}

@router.post('/products/{product_id}/approval')
def decide_product(product_id:str,data:ApprovalIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require(user,db,'product.approve');p=db.get(Product,product_id)
    if not p: raise HTTPException(404,'Product not found')
    require_product_owner(p,user)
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
        tenant_id=retailer_owner_id(user)
        if tenant_id: query=query.where(or_(Product.retailer_id==tenant_id,Product.retailer_id.is_(None)))
    if scope is not None: query=query.where(or_(Inventory.branch_id.in_(scope),Inventory.branch_id.is_(None)))
    if branch_id:
        if scope is not None and branch_id not in scope: raise HTTPException(403,'Branch access denied')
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
    require_product_owner(p,user)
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
    if user.role.code != "super_admin":
        tenant_id=retailer_owner_id(user)
        if tenant_id: q=q.join(Product,StockMovement.product_id==Product.id).where(or_(Product.retailer_id==tenant_id,Product.retailer_id.is_(None)))
    if scope is not None:q=q.where(or_(StockMovement.branch_id.in_(scope),StockMovement.branch_id.is_(None)))
    if branch_id:
        if scope is not None and branch_id not in scope: raise HTTPException(403,'Branch access denied')
        q=q.where(StockMovement.branch_id==branch_id)
    if product_id:q=q.where(StockMovement.product_id==product_id)
    rows=db.scalars(q.order_by(StockMovement.created_at.desc()).offset((max(1,page)-1)*min(100,max(1,page_size))).limit(min(100,max(1,page_size)))).all()
    return [{'id':m.id,'product_id':m.product_id,'variant_id':m.variant_id,'branch_id':m.branch_id,'movement_type':m.movement_type,'quantity_delta':m.quantity_delta,'balance_after':m.balance_after,'reference':m.reference,'reason':m.reason,'created_at':m.created_at} for m in rows]
