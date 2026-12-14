# Menmozhi Retail – PR #75 working patch

Base: PR #74 release source (49a03bd58de4fa2a87b8324864cc2ddc8e2fc0d2)
Branch: pr-75-marketplace-redesign

## Implemented in the current branch
- Premium Menmozhi marketplace directory and shared navy/gold/ivory design tokens.
- Desktop filters and mobile slide-in filter drawer, including category, brand, location, price range, stock availability, discounted listings and Virtual Try-On availability.
- Public marketplace product and service listing cards; guest users can browse retailer product and service detail pages without authentication.
- Public service provider profile details from tenant business profile and branding settings.
- Seller-controlled service offer pricing per service, including enable/disable, optional start/end dates, price validation and effective offer pricing in listings, detail pages and bookings.
- Tenant-level store-wide service offer defaults with discount percentage and optional schedule, managed in Storefront Settings. Active per-service offers take precedence over store defaults. Marketplace feed, public service details and booking quotes use the effective offer price.
- Unit tests for store-wide offer precedence, expiry and disabled-state behavior in backend/tests/test_service_offer_pricing.py.
- Service reviews linked to completed customer bookings, one review per booking, customer edit/delete, public rating aggregates, reporting and Super Admin moderation/report queue.
- Service gallery upload, primary image ordering controls, reorder/remove UI.
- Product and service upload optimisation to WebP, max 1920px longest edge, high-quality compression targeting <1 MB, transparency preservation and orientation correction.
- Dry-run/apply script for existing uploaded product, variant and service gallery images. Original files are retained; database references update only when run with --apply.
- Marketplace product cards show retailer-store stock availability, including “Not available in this retailer store” when no available stock is recorded.
- Guest product browsing/cart is retained in local storage; unavailable products remain discoverable but purchase actions are disabled. Checkout currently requires sign-in/customer account; after sign-in, guest cart transfers to server cart and checkout resumes. This is not anonymous order creation.
- Public product/service listing/detail APIs accept anonymous access; booking, order placement, cart sync and review/report actions still enforce authenticated customer permissions.

## Database migrations added
- 0031_service_reviews
- 0032_service_offer_pricing
- 0033_service_review_reports

All migrations remain unapplied to production.

## Verification status
- Added unit tests for image optimisation, transparency preservation and upload size limits in backend/tests/test_image_optimizer.py.
- Static integration review confirms the service-review router is registered, service review model is imported by the model package, and Alembic loads model metadata.
- GitHub Actions workflow `.github/workflows/retail-ci.yml` exists and defines frontend build, backend compile/tests and app import checks. GitHub API reports the workflow is `disabled_manually`; this is why no runs are being created. It must be re-enabled in repository Actions settings before CI can execute. No remote CI result is available.
- Full frontend production build, backend test suite, runtime API tests and migration dry-run have NOT been executed in this environment. Local/staging verification is still required before merge/deploy.
- Store-wide service offer defaults are implemented in this branch. Runtime API/UI verification is still pending.
- Guest cart handoff to authenticated checkout is implemented; fully anonymous guest order creation remains unimplemented. The current order model and checkout path require a registered customer identity and saved delivery address. Anonymous checkout needs a separate secure guest-order identity/access mechanism and corresponding changes to order lookup, payment verification, notifications and retailer order views; it must not be implemented by weakening order ownership checks.

## Safe existing-image migration
Run from backend/:
  python scripts/optimize_existing_marketplace_images.py
  python scripts/optimize_existing_marketplace_images.py --apply
The first command is a dry run. Review counts before using --apply. Existing originals are retained for rollback.

## Production safety
- No production server, database, migration, .env, order, customer or uploaded media data has been changed by these commits.
- Do not deploy until local/staging tests pass, migrations are reviewed, and existing-image dry-run output is reviewed.