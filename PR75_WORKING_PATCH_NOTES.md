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

## Anonymous checkout and service booking implementation (Dec 14, 2026)

Implemented on the PR #75 branch; production has not been changed.

### Product guest checkout
- Retail orders can now be created without a registered `users` row; `retail_orders.user_id` is nullable while existing registered-customer records remain supported.
- Guest checkout requires name, email, mobile number, and complete delivery address (address line 2 optional).
- Guest cart lines are submitted from browser storage, but product publication, tenant ownership, variants, stock, current prices, tax and shipping are recalculated by the server.
- Checkout uses a client-held random guest access token; only its SHA-256 hash is stored on the order. Token access expires after 30 days.
- Added token-protected guest order status, Razorpay verification, abandoned-payment and non-production simulation endpoints.
- Guest payment verification repeats signature verification and independently confirms the captured gateway payment amount, currency and order ID before consuming reserved inventory.
- Existing order notification worker now sends email to guest email addresses as well as registered customers.
- Retailer order queries now use an outer join to the registered user record, and order serialization/export includes guest contact details. Tenant scoping remains based on the order's tenant/retailer/branch scope.
- Frontend guest checkout collects contact and delivery details, supports the existing store payment modes, and retains the access token for secure guest order access.

### Guest service bookings
- Service booking now accepts guest name, email and phone when unauthenticated.
- Service address is mandatory for both guest and registered-customer service bookings.
- Guest booking access token hash and 30-day expiry are stored; raw token is returned once.
- Added token-protected guest booking status endpoint and guest booking status display on the service page.
- Retailer booking list now includes guest booking contact details using an outer join.
- Added an RQ-queued service booking email workflow that notifies the provider and customer when SMTP is configured.

### Database migration
- Added Alembic revision `0034_guest_checkout`, down revision `0033_service_review_reports`.
- Adds nullable guest identity/token columns and indexes to retail orders and service bookings; makes retail order user_id, service booking customer_id, and commerce activity user_id nullable.
- Existing registered-customer data is retained.

### Important validation and remaining work
- This branch has not been built or tested locally. The current GitHub Actions workflow was previously found manually disabled; re-enable it before relying on CI.
- Migration has not been run or dry-run against a database.
- No production deployment or migration has occurred.
- Service bookings currently remain booking requests (the existing service-booking feature does not have a payment gateway flow). Guest booking email notifications are queued through the existing notifications worker; in-app service-booking notification badges are not added.
- Guest product order token is stored in browser session storage; customer should retain that browser session for guest tracking. No email magic-link delivery has been added.
- Review and test all checkout paths, webhook interactions, admin order exports, service booking listing, and migration downgrade before merge/deployment.
