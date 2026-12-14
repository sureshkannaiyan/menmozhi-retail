# Menmozhi Retail – PR #75 working patch

Base: supplied PR #74 source archive (`menmozhi-retail-main(1).zip`)
Visual reference: supplied `menmozhi_marketplace_sticky_animated_header_v5.zip`

## Implemented in this working patch
- Rebuilt the public marketplace directory around the supplied Menmozhi navy/gold/ivory visual identity.
- Added editorial story sections using the supplied design ZIP's image assets.
- Moved filters to a sticky left sidebar on desktop and a slide-in drawer on mobile.
- Replaced the public "Login to view details" card CTA with Add to Cart, Buy Now, Virtual Try-On, and Book/Enquire action labels. Actions route to the relevant authenticated detail/action flow.
- Added regular/offer price fields to the public product feed using existing `selling_price` and `discount_price` data, with derived discount percentage.
- Added service slug and complete service image list to the public feed.
- Added authenticated multi-image service upload UI and API route, using the existing persistent product-media storage mount.
- Added shared Menmozhi palette overrides for the authenticated app, dashboards, storefront and common controls.
- Added global `object-fit: contain` rules for common product/service/dashboard image surfaces to avoid cropping.

## Important remaining work before production deployment
- Service review/rating persistence, booking-verified review rules, moderation and rating aggregation are not implemented in this patch.
- Service-level offer pricing and store-wide/individual offer configuration UI + database migration are not implemented yet. The feed currently exposes service base price and placeholder offer fields.
- Product Add to Cart/Buy Now actions currently route through the existing product detail/storefront authentication flow; a public guest cart/checkout flow is not added.
- Product/service detail seller profiles and service review UI still need to be completed and tested against actual storefront payloads.
- The full frontend production build could not be run in this environment because `npm ci` timed out and Vite was not installed. Backend modified modules pass Python bytecode compilation.
- Do not deploy this patch to production yet. Review and complete the remaining items, then run the frontend build, backend test suite, migrations and staging smoke tests.

## Safety
- No production database or server was changed.
- No production `.env`, credentials, user data or customer order data is included intentionally.
