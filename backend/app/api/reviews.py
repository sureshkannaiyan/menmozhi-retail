from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select, func, desc
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.api.deps import current_user, allow_roles
from app.models import Product, ProductReview, User, RetailOrder, RetailOrderItem, AuditLog

router = APIRouter(prefix='/reviews', tags=['product reviews'])

def payload(review, customer_name=None):
    return {'id': review.id, 'product_id': review.product_id, 'customer_id': review.customer_id,
            'customer_name': customer_name or 'Customer', 'rating': review.rating, 'comment': review.comment,
            'is_visible': review.is_visible, 'verified_purchase': review.verified_purchase,
            'created_at': review.created_at.isoformat(), 'updated_at': review.updated_at.isoformat()}

def clean_review(data):
    if not isinstance(data, dict): raise HTTPException(422, 'Review data must be an object')
    rating=data.get('rating')
    if isinstance(rating, bool) or not isinstance(rating, int) or rating < 1 or rating > 5:
        raise HTTPException(422, 'Rating must be a whole number from 1 to 5')
    comment=data.get('comment')
    if not isinstance(comment, str): raise HTTPException(422, 'Comment is required')
    comment=comment.strip()
    if len(comment) < 3 or len(comment) > 3000: raise HTTPException(422, 'Comment must contain 3 to 3,000 characters')
    return rating, comment

def purchased(db, user_id, product_id):
    order = db.scalar(select(RetailOrder.id).join(RetailOrderItem, RetailOrderItem.order_id==RetailOrder.id)
        .where(RetailOrder.user_id==user_id, RetailOrderItem.product_id==product_id,
               ((RetailOrder.payment_status=='paid') | (RetailOrder.status.in_(['delivered','completed'])))).limit(1))
    return bool(order)

@router.get('/products/{product_id}')
def list_product_reviews(product_id: str, page: int=Query(1, ge=1), page_size: int=Query(10, ge=1, le=50), db: Session=Depends(get_db)):
    product=db.get(Product, product_id)
    if not product or product.is_archived or not product.is_published or product.status!='approved': raise HTTPException(404, 'Product not found')
    base=select(ProductReview).where(ProductReview.product_id==product_id, ProductReview.is_visible.is_(True), ProductReview.is_deleted.is_(False))
    total=db.scalar(select(func.count()).select_from(base.subquery())) or 0
    average=db.scalar(select(func.avg(ProductReview.rating)).where(ProductReview.product_id==product_id,ProductReview.is_visible.is_(True),ProductReview.is_deleted.is_(False)))
    counts={int(r):int(c) for r,c in db.execute(select(ProductReview.rating,func.count()).where(ProductReview.product_id==product_id,ProductReview.is_visible.is_(True),ProductReview.is_deleted.is_(False)).group_by(ProductReview.rating)).all()}
    rows=db.scalars(base.order_by(desc(ProductReview.created_at)).offset((page-1)*page_size).limit(page_size)).all()
    names={u.id:u.full_name for u in db.scalars(select(User).where(User.id.in_([x.customer_id for x in rows]))).all()} if rows else {}
    return {'items':[payload(x,names.get(x.customer_id)) for x in rows], 'total':total, 'page':page, 'page_size':page_size,
            'average_rating':round(float(average or 0),2), 'rating_counts':{str(i):counts.get(i,0) for i in range(1,6)}}

@router.post('/products/{product_id}', status_code=201)
def create_review(product_id: str, data: dict, user: User=Depends(current_user), db: Session=Depends(get_db)):
    if user.role.code != 'customer': raise HTTPException(403, 'Only customer accounts can submit product reviews')
    product=db.scalar(select(Product).where(Product.id==product_id,Product.is_archived.is_(False),Product.is_published.is_(True),Product.status=='approved'))
    if not product: raise HTTPException(404,'Product not found')
    rating,comment=clean_review(data)
    existing=db.scalar(select(ProductReview).where(ProductReview.product_id==product_id,ProductReview.customer_id==user.id))
    if existing:
        if existing.is_deleted: raise HTTPException(409,'Your previous review was removed. Contact store support if you need it restored.')
        raise HTTPException(409,'You have already reviewed this product. Edit your existing review instead.')
    row=ProductReview(product_id=product_id,customer_id=user.id,rating=rating,comment=comment,verified_purchase=purchased(db,user.id,product_id))
    db.add(row); db.commit(); db.refresh(row)
    return payload(row,user.full_name)

@router.get('/products/{product_id}/mine')
def my_product_review(product_id: str, user: User=Depends(current_user), db: Session=Depends(get_db)):
    if user.role.code!='customer': raise HTTPException(403,'Customer account required')
    row=db.scalar(select(ProductReview).where(ProductReview.product_id==product_id,ProductReview.customer_id==user.id,ProductReview.is_deleted.is_(False)))
    return payload(row,user.full_name) if row else None

@router.put('/{review_id}')
def update_own_review(review_id: str, data: dict, user: User=Depends(current_user), db: Session=Depends(get_db)):
    if user.role.code!='customer': raise HTTPException(403,'Customer account required')
    row=db.get(ProductReview,review_id)
    if not row or row.customer_id!=user.id or row.is_deleted: raise HTTPException(404,'Review not found')
    rating,comment=clean_review(data); row.rating=rating; row.comment=comment; row.updated_at=datetime.now(timezone.utc)
    db.commit(); db.refresh(row); return payload(row,user.full_name)

@router.delete('/{review_id}', status_code=204)
def delete_own_review(review_id: str, user: User=Depends(current_user), db: Session=Depends(get_db)):
    if user.role.code!='customer': raise HTTPException(403,'Customer account required')
    row=db.get(ProductReview,review_id)
    if not row or row.customer_id!=user.id or row.is_deleted: raise HTTPException(404,'Review not found')
    row.is_deleted=True; row.is_visible=False; row.updated_at=datetime.now(timezone.utc); db.commit()

@router.get('/admin')
def admin_reviews(q: str|None=None, visibility: str='all', page: int=Query(1,ge=1), page_size: int=Query(25,ge=1,le=100), user: User=Depends(allow_roles('super_admin')), db: Session=Depends(get_db)):
    query=select(ProductReview,User.full_name,Product.name).join(User,User.id==ProductReview.customer_id).join(Product,Product.id==ProductReview.product_id)
    if visibility=='visible': query=query.where(ProductReview.is_visible.is_(True),ProductReview.is_deleted.is_(False))
    elif visibility=='hidden': query=query.where(ProductReview.is_visible.is_(False),ProductReview.is_deleted.is_(False))
    elif visibility=='deleted': query=query.where(ProductReview.is_deleted.is_(True))
    if q: query=query.where((Product.name.ilike(f'%{q}%')) | (User.full_name.ilike(f'%{q}%')) | (ProductReview.comment.ilike(f'%{q}%')))
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows=db.execute(query.order_by(desc(ProductReview.created_at)).offset((page-1)*page_size).limit(page_size)).all()
    return {'items':[dict(**payload(r[0],r[1]),product_name=r[2],moderation_note=r[0].moderation_note) for r in rows], 'total':total,'page':page,'page_size':page_size}

@router.patch('/admin/{review_id}')
def moderate_review(review_id: str, data: dict, request: Request, user: User=Depends(allow_roles('super_admin')), db: Session=Depends(get_db)):
    row=db.get(ProductReview,review_id)
    if not row: raise HTTPException(404,'Review not found')
    allowed={'rating','comment','is_visible','is_deleted','moderation_note'}
    if set(data)-allowed: raise HTTPException(400,'Unsupported moderation fields')
    before={'rating':row.rating,'comment':row.comment,'is_visible':row.is_visible,'is_deleted':row.is_deleted,'moderation_note':row.moderation_note}
    if 'rating' in data:
        if isinstance(data['rating'],bool) or not isinstance(data['rating'],int) or not 1<=data['rating']<=5: raise HTTPException(422,'Rating must be from 1 to 5')
        row.rating=data['rating']
    if 'comment' in data:
        if not isinstance(data['comment'],str) or not 3<=len(data['comment'].strip())<=3000: raise HTTPException(422,'Comment must contain 3 to 3,000 characters')
        row.comment=data['comment'].strip()
    for field in ('is_visible','is_deleted'):
        if field in data:
            if not isinstance(data[field],bool): raise HTTPException(422,f'{field} must be boolean')
            setattr(row,field,data[field])
    if row.is_deleted: row.is_visible=False
    if 'moderation_note' in data: row.moderation_note=(str(data['moderation_note']).strip() or None)[:500]
    row.moderated_by=user.id; row.updated_at=datetime.now(timezone.utc)
    after={'rating':row.rating,'comment':row.comment,'is_visible':row.is_visible,'is_deleted':row.is_deleted,'moderation_note':row.moderation_note}
    db.add(AuditLog(actor_user_id=user.id,action='review.moderate',resource_type='product_review',resource_id=row.id,before_data=before,after_data=after,reason=row.moderation_note,ip_address=request.client.host if request.client else None))
    db.commit(); db.refresh(row)
    customer=db.get(User,row.customer_id)
    return dict(**payload(row,customer.full_name if customer else None),moderation_note=row.moderation_note)
