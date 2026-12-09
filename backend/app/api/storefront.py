from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, or_, and_, func, exists
from sqlalchemy.orm import Session
from decimal import Decimal
from app.core.database import get_db
from app.models.catalog import Product, ProductImage, ProductVariant, Category, Inventory
from app.models.core import BusinessSetting, Branch
from app.api.deps import allow_roles, current_user, has_permission
from app.models.core import User
from app.core.config import settings
from app.api.commerce import money

router = APIRouter(prefix="/storefront", tags=["storefront"])

def storefront_manage_access(user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code in ("admin","super_admin") or has_permission(db,user,"storefront.manage"):
        return user
    raise HTTPException(403,"Missing permission: storefront.manage")


def inventory_branch_scope(branch_id=None):
    if branch_id:
        # Unassigned stock is shared with every active branch.
        return or_(Inventory.branch_id.is_(None), Inventory.branch_id == branch_id)
    active_branch_ids=select(Branch.id).where(Branch.is_active.is_(True))
    return or_(Inventory.branch_id.is_(None), Inventory.branch_id.in_(active_branch_ids))


def has_variant_inventory(db, product_id, variant_id):
    tracked=exists(
        select(Inventory.id).where(
            Inventory.product_id == product_id,
            Inventory.variant_id == variant_id,
        )
    )
    return bool(db.scalar(select(tracked)))


def available_stock(db, product_id, variant_id=None, branch_id=None):
    total=db.scalar(
        select(func.coalesce(func.sum(Inventory.quantity-Inventory.reserved_quantity),0))
        .where(
            Inventory.product_id == product_id,
            Inventory.variant_id == variant_id,
            inventory_branch_scope(branch_id),
        )
    )
    return max(0, int(total or 0))


def product_payload(p, db, branch_id=None):
    images=db.scalars(select(ProductImage).where(ProductImage.product_id==p.id).order_by(ProductImage.sort_order, ProductImage.created_at)).all()
    variants=db.scalars(select(ProductVariant).where(ProductVariant.product_id==p.id, ProductVariant.is_active.is_(True))).all()
    base_stock=available_stock(db,p.id,None,branch_id)
    variant_payload=[]
    unmanaged_variant_exists=False
    tracked_variant_stock=0
    for v in variants:
        variant_managed=has_variant_inventory(db,p.id,v.id)
        vstock=available_stock(db,p.id,v.id,branch_id) if variant_managed else base_stock
        if variant_managed:
            tracked_variant_stock+=vstock
        else:
            unmanaged_variant_exists=True
        variant_payload.append({
            "id":v.id,
            "sku":v.sku,
            "name":v.name,
            "attributes":v.attributes or {},
            "selling_price":str(v.selling_price) if v.selling_price is not None else None,
            "image_url":v.image_url,
            "stock":vstock,
            "in_stock":vstock>0,
            "stock_shared":not variant_managed,
        })
    # The shared base-stock pool is counted once, even when several options use it.
    stock=tracked_variant_stock+(base_stock if unmanaged_variant_exists or not variants else 0)
    return {
        "id":p.id,"sku":p.sku,"name":p.name,"category_id":p.category_id,
        "brand":p.brand,"description":p.description,"attributes":p.attributes or {},
        "selling_price":str(p.discount_price or p.selling_price),"mrp":str(p.selling_price),
        "currency":p.currency,"tax_rate":str(p.tax_rate),"vto_eligible":p.vto_eligible,
        "stock":stock,"in_stock":stock>0,"stock_status":"in_stock" if stock>0 else "out_of_stock",
        "images":[{"id":i.id,"image_url":i.image_url,"alt_text":i.alt_text,"is_primary":i.is_primary} for i in images],
        "variants":variant_payload,
    }

@router.get('/config')
def storefront_config(db:Session=Depends(get_db)):
    rows=db.scalars(select(BusinessSetting)).all(); cfg={r.key:r.value for r in rows}
    identity=cfg.get('business_profile') or cfg.get('profile',{})
    branding=cfg.get('business_branding',{})
    homepage=cfg.get('homepage_settings',{})
    return {"business":identity,"branding":branding,"homepage":homepage,"currency":identity.get('currency','INR')}

@router.get('/branches')
def storefront_branches(db:Session=Depends(get_db)):
    rows=db.scalars(select(Branch).where(Branch.is_active.is_(True)).order_by(Branch.name)).all()
    return [{"id":b.id,"name":b.name,"city":b.city,"state":b.state,"pincode":b.pincode} for b in rows]

@router.get('/categories')
def storefront_categories(db:Session=Depends(get_db)):
    rows=db.scalars(select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order,Category.name)).all()
    return [{"id":c.id,"name":c.name,"slug":c.slug,"parent_id":c.parent_id} for c in rows]

@router.get('/products')
def storefront_products(q:str|None=None,category_id:str|None=None,brand:str|None=None,min_price:Decimal|None=None,max_price:Decimal|None=None,stock:str|None=None,branch_id:str|None=None,sort:str='newest',page:int=1,page_size:int=24,db:Session=Depends(get_db)):
    page=max(1,page); page_size=min(60,max(1,page_size))
    query=select(Product).where(Product.is_archived.is_(False),Product.is_published.is_(True),Product.status=='approved')
    if q:
        term=q.strip()
        if term:
            variant_match=exists(select(ProductVariant.id).where(ProductVariant.product_id==Product.id,or_(ProductVariant.sku.ilike(f'%{term}%'),ProductVariant.barcode.ilike(f'%{term}%'),ProductVariant.name.ilike(f'%{term}%'))))
            category_match=exists(select(Category.id).where(Category.id==Product.category_id,Category.name.ilike(f'%{term}%')))
            query=query.where(or_(Product.name.ilike(f'%{term}%'),Product.sku.ilike(f'%{term}%'),Product.barcode.ilike(f'%{term}%'),Product.id==term,Product.brand.ilike(f'%{term}%'),Product.description.ilike(f'%{term}%'),variant_match,category_match))
    if category_id: query=query.where(Product.category_id==category_id)
    if brand: query=query.where(Product.brand.ilike(f'%{brand}%'))
    if min_price is not None: query=query.where(func.coalesce(Product.discount_price,Product.selling_price)>=min_price)
    if max_price is not None: query=query.where(func.coalesce(Product.discount_price,Product.selling_price)<=max_price)
    stock=(stock or '').strip().lower()
    if stock not in ('','in_stock','out_of_stock'):
        stock=''
    if stock in ('in_stock','out_of_stock') or branch_id:
        variant_available=exists(
            select(Inventory.id)
            .join(ProductVariant, ProductVariant.id==Inventory.variant_id)
            .where(
                Inventory.product_id==Product.id,
                ProductVariant.is_active.is_(True),
                Inventory.quantity>Inventory.reserved_quantity,
                inventory_branch_scope(branch_id),
            )
        )
        active_variants=exists(
            select(ProductVariant.id).where(
                ProductVariant.product_id==Product.id,
                ProductVariant.is_active.is_(True),
            )
        )
        unmanaged_variants=exists(
            select(ProductVariant.id).where(
                ProductVariant.product_id==Product.id,
                ProductVariant.is_active.is_(True),
                ~exists(
                    select(Inventory.id).where(
                        Inventory.product_id==Product.id,
                        Inventory.variant_id==ProductVariant.id,
                    )
                ),
            )
        )
        base_available=exists(
            select(Inventory.id).where(
                Inventory.product_id==Product.id,
                Inventory.variant_id.is_(None),
                Inventory.quantity>Inventory.reserved_quantity,
                inventory_branch_scope(branch_id),
            )
        )
        base_relevant=and_(base_available,or_(~active_variants,unmanaged_variants))
        available=or_(variant_available,base_relevant)
        if stock=='in_stock': query=query.where(available)
        elif stock=='out_of_stock': query=query.where(~available)
        elif branch_id:
            variant_rows=exists(
                select(Inventory.id)
                .join(ProductVariant, ProductVariant.id==Inventory.variant_id)
                .where(Inventory.product_id==Product.id,ProductVariant.is_active.is_(True),Inventory.quantity>Inventory.reserved_quantity,inventory_branch_scope(branch_id))
            )
            base_rows=exists(
                select(Inventory.id).where(
                    Inventory.product_id==Product.id,
                    Inventory.variant_id.is_(None),
                    Inventory.quantity>Inventory.reserved_quantity,
                    inventory_branch_scope(branch_id),
                )
            )
            base_rows_relevant=and_(base_rows,or_(~active_variants,unmanaged_variants))
            query=query.where(or_(variant_rows,base_rows_relevant))
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    sort=(sort or 'newest').strip().lower()
    if sort=='price_low':
        query=query.order_by(func.coalesce(Product.discount_price,Product.selling_price).asc(),Product.created_at.desc(),Product.id.asc())
    elif sort=='price_high':
        query=query.order_by(func.coalesce(Product.discount_price,Product.selling_price).desc(),Product.created_at.desc(),Product.id.asc())
    else:
        query=query.order_by(Product.created_at.desc(),Product.id.desc())
    rows=db.scalars(query.offset((page-1)*page_size).limit(page_size)).all()
    return {"items":[product_payload(p,db,branch_id) for p in rows],"total":total,"page":page,"page_size":page_size,"pages":(total+page_size-1)//page_size}

@router.get('/products/{product_id}')
def storefront_product(product_id:str,branch_id:str|None=None,db:Session=Depends(get_db)):
    p=db.scalar(select(Product).where(Product.id==product_id,Product.is_archived.is_(False),Product.is_published.is_(True),Product.status=='approved'))
    if not p: raise HTTPException(404,'Product not found')
    return product_payload(p,db,branch_id)

@router.get('/admin/config')
def storefront_admin_config(user=Depends(storefront_manage_access),db:Session=Depends(get_db)):
    rows=db.scalars(select(BusinessSetting).where(BusinessSetting.key.in_(['business_branding','homepage_settings']))).all()
    values={r.key:r.value for r in rows}
    return {'branding':values.get('business_branding',{}),'homepage':values.get('homepage_settings',{})}

@router.put('/admin/config')
def storefront_admin_update(data:dict,user=Depends(storefront_manage_access),db:Session=Depends(get_db)):
    allowed={'business_branding','homepage_settings'}
    if set(data)-allowed: raise HTTPException(400,'Only branding and homepage settings can be updated here')
    for key,value in data.items():
        if not isinstance(value,dict): raise HTTPException(400,f'{key} must be an object')
        row=db.scalar(select(BusinessSetting).where(BusinessSetting.key==key))
        if row: row.value=value
        else: db.add(BusinessSetting(key=key,value=value))
    db.commit()
    return {'saved':True}


@router.get('/admin/settings')
def commerce_admin_settings(user:User=Depends(storefront_manage_access),db:Session=Depends(get_db)):
 row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='commerce_settings')); cfg=row.value if row and isinstance(row.value,dict) else {}
 return {'cod_enabled':bool(cfg.get('cod_enabled',settings.COD_ENABLED)),'shipping_fee':str(money(cfg.get('shipping_fee',settings.DEFAULT_SHIPPING_FEE)))}

@router.put('/admin/settings')
def commerce_admin_update_settings(data:dict,user:User=Depends(storefront_manage_access),db:Session=Depends(get_db)):
 if set(data)-{'cod_enabled','shipping_fee'}: raise HTTPException(400,'Unsupported commerce setting')
 row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=='commerce_settings')); cfg=dict(row.value or {}) if row and isinstance(row.value,dict) else {}
 if 'cod_enabled' in data:
  if not isinstance(data['cod_enabled'],bool): raise HTTPException(400,'cod_enabled must be true or false')
  cfg['cod_enabled']=data['cod_enabled']
 if 'shipping_fee' in data:
  try: fee=money(data['shipping_fee'])
  except Exception: raise HTTPException(400,'Invalid shipping fee')
  if fee<0: raise HTTPException(400,'Shipping fee cannot be negative')
  cfg['shipping_fee']=str(fee)
 if row: row.value=cfg
 else: db.add(BusinessSetting(key='commerce_settings',value=cfg))
 db.commit(); return {'saved':True,'cod_enabled':bool(cfg.get('cod_enabled',settings.COD_ENABLED)),'shipping_fee':str(money(cfg.get('shipping_fee',settings.DEFAULT_SHIPPING_FEE)))}
