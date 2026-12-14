"""One-time migration for previously uploaded marketplace images.

Run from backend/:
  python scripts/optimize_existing_marketplace_images.py          # dry run
  python scripts/optimize_existing_marketplace_images.py --apply   # write WebP copies and update DB references

Original image files are intentionally retained for rollback.
"""
import argparse
import uuid
from pathlib import Path
from urllib.parse import urlparse

from app.core.database import SessionLocal
from app.core.storage import PRODUCT_UPLOADS
from app.models.catalog import ProductImage, ProductVariant
from app.models.services import ServiceListing
from app.services.image_optimizer import optimise_marketplace_image

def local_upload_path(url):
    if not url or url.startswith(("http://", "https://", "data:")):
        return None
    path = urlparse(url).path
    prefix = "/uploads/products/"
    if not path.startswith(prefix):
        return None
    relative = path[len(prefix):]
    candidate = (PRODUCT_UPLOADS / relative).resolve()
    root = PRODUCT_UPLOADS.resolve()
    if root not in candidate.parents or not candidate.is_file():
        return None
    return candidate

def optimise_url(url, apply):
    source = local_upload_path(url)
    if not source or source.suffix.lower() == ".webp":
        return url, False
    optimized, width, height = optimise_marketplace_image(source.read_bytes())
    new_name = f"{uuid.uuid4().hex}.webp"
    target = source.parent / new_name
    new_url = urlparse(url).path
    new_url = new_url[:len("/uploads/products/")] + str(target.relative_to(PRODUCT_UPLOADS)).replace("\\", "/")
    if apply:
        target.write_bytes(optimized)
    return new_url, True

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="write optimised files and update database references")
    args = parser.parse_args()
    db = SessionLocal()
    changed = skipped = 0
    try:
        for row in db.query(ProductImage).all():
            new_url, did_change = optimise_url(row.image_url, args.apply)
            if did_change:
                changed += 1
                if args.apply:
                    row.image_url = new_url
            else:
                skipped += 1
        for row in db.query(ProductVariant).all():
            if row.image_url:
                new_url, did_change = optimise_url(row.image_url, args.apply)
                if did_change:
                    changed += 1
                    if args.apply:
                        row.image_url = new_url
                else:
                    skipped += 1
        for row in db.query(ServiceListing).all():
            images = list(row.images or [])
            updated = []
            changed_row = False
            for url in images:
                new_url, did_change = optimise_url(url, args.apply)
                updated.append(new_url)
                if did_change:
                    changed += 1
                    changed_row = True
                else:
                    skipped += 1
            if changed_row and args.apply:
                row.images = updated
        if args.apply:
            db.commit()
        else:
            db.rollback()
        print(f"Mode: {'APPLY' if args.apply else 'DRY RUN'}")
        print(f"Images to optimise / optimised: {changed}")
        print(f"Skipped (already WebP, external, missing or unsupported path): {skipped}")
        print("Original files retained. Database references changed only in --apply mode.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

if __name__ == "__main__":
    main()
