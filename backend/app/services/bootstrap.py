from sqlalchemy import select
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.core.config import settings
from app.models import Role, User, Permission, RolePermission
from app.models.catalog import Category
ROLES=[('super_admin','Super Admin'),('admin','Admin'),('end_user','End User'),('customer','Customer')]
PERMISSIONS = {
    'user.view':'View users and staff', 'user.create':'Create staff accounts', 'user.edit':'Edit staff accounts',
    'user.disable':'Enable or disable accounts', 'role.manage':'Manage role and permission assignments',
    'branch.view':'View branches', 'branch.manage':'Create and update branches',
    'business.view':'View business profile', 'business.manage':'Manage business profile',
    'operations.view':'View live operations', 'report.view':'View reports',
    'product.create':'Create products', 'product.edit':'Edit products', 'product.approve':'Approve products',
    'category.manage':'Manage product categories', 'product.image':'Upload product images',
    'inventory.update':'Update inventory', 'inventory.transfer':'Transfer inventory',
    'invoice.create':'Create invoices', 'crm.manage':'Manage CRM', 'billing.configure':'Configure billing',
    'tryon.credits.allocate':'Allocate Virtual Try-On AI credits to customers','orders.view':'View retailer order notifications',
    'storefront.manage':'Manage storefront branding and checkout settings',
    'orders.manage':'Update order payment and fulfilment status',
}
DEFAULT_ROLE_PERMISSIONS = {
    'admin': list(PERMISSIONS),
    'end_user': ['user.view','branch.view','product.create','product.edit','product.approve','inventory.update','tryon.credits.allocate','crm.manage','report.view','orders.view','orders.manage','storefront.manage','billing.configure'],
    'customer': [], 'super_admin': list(PERMISSIONS),
}
def bootstrap():
    with SessionLocal() as db:
        for code,name in ROLES:
            if not db.scalar(select(Role).where(Role.code==code)): db.add(Role(code=code,name=name))
        for code, description in PERMISSIONS.items():
            if not db.scalar(select(Permission).where(Permission.code == code)):
                db.add(Permission(code=code, description=description))
        db.commit()
        # Seed practical retail categories so the product form is usable on a fresh install.
        default_categories = [('Sarees','sarees'),('Clothing','clothing'),('Jewellery','jewellery'),('Beauty & Personal Care','beauty-personal-care'),('Accessories','accessories'),('Footwear','footwear'),('Home & Living','home-living'),('Others','others')]
        for order, (name, slug) in enumerate(default_categories):
            if not db.scalar(select(Category).where(Category.slug == slug)):
                db.add(Category(name=name, slug=slug, sort_order=order, is_active=True))
        db.commit()
        for role_code, codes in DEFAULT_ROLE_PERMISSIONS.items():
            role = db.scalar(select(Role).where(Role.code == role_code))
            for code in codes:
                perm = db.scalar(select(Permission).where(Permission.code == code))
                if role and perm and not db.scalar(select(RolePermission).where(RolePermission.role_id == role.id, RolePermission.permission_id == perm.id)):
                    db.add(RolePermission(role_id=role.id, permission_id=perm.id))
        db.commit()
        admin=db.scalar(select(User).where(User.email==settings.ADMIN_EMAIL.lower()))
        if not admin:
            role=db.scalar(select(Role).where(Role.code=='admin'))
            db.add(User(email=settings.ADMIN_EMAIL.lower(),full_name=settings.ADMIN_FULL_NAME,password_hash=hash_password(settings.ADMIN_PASSWORD),role_id=role.id,is_active=True,is_verified=True)); db.commit()
        # Only an explicitly configured existing account can be promoted to Super Admin.
        # This avoids hard-coding privileged email addresses in application code.
        if settings.SUPER_ADMIN_EMAIL.strip():
            super_admin = db.scalar(select(User).where(User.email == settings.SUPER_ADMIN_EMAIL.strip().lower()))
            super_admin_role = db.scalar(select(Role).where(Role.code == "super_admin"))
            if super_admin and super_admin_role and super_admin.role_id != super_admin_role.id:
                super_admin.role_id = super_admin_role.id
                db.commit()
