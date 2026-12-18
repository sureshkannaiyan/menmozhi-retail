# Guest Virtual Try-On, image credits and responsive UX

## Kiosk guest sessions

- Opening /kiosk does not require sign-in. Selecting Try-On opens /try-on?mode=kiosk.
- The backend creates a temporary customer-role record and a high-entropy random guest token. Only the SHA-256 token digest is stored in PostgreSQL. The browser receives an HTTP-only, Secure-in-production, SameSite=Lax cookie scoped to the Try-On API.
- The guest cookie is valid for up to 30 days. Jobs, result history, usage counts and purchased image credits are owned by that temporary guest identity, and are inaccessible to other guest tokens or ordinary customer accounts.
- A rate limit restricts creation to 20 new guest sessions per IP address per hour. Guest sessions use the existing customer daily Try-On allowance and the same image-processing consent requirement as customer accounts.
- Use New Visitor on the kiosk, or End this visitor session on the Try-On page, between shoppers. This revokes the previous guest token and clears its cookie. A new shopper then receives a new isolated guest identity. Do not leave a kiosk session active between shoppers.
- Guest credit purchases do not transfer to a signed-in customer or another browser. Keep the same browser and cookie to use the purchased credits. Clearing site data or ending the guest session ends access to those credits and history.
- Guest identities are internal temporary customer records using the reserved guest.menmozhi.invalid email domain. Admin history masks their email.

## Image input/output accounting

Each per-view image edit currently uses two input images: the customer's selected view and the selected catalogue product or uploaded physical-garment reference. Each view produces one output image. Accordingly, a single-view paid edit reserves 2 input image credits and 1 output image credit; a four-view paid edit reserves 8 input image credits and 4 output image credits.

The daily free allowance applies to output views. Existing assigned AI wallet credits remain an all-in per-output allowance for backward compatibility. New purchased image bundles reserve input and output credits separately. A failed job or unavailable queue returns its reserved legacy and purchased credits exactly once.

The Try-On history endpoint reports input and output image counts and separates legacy versus purchased credit usage. The history screen fetches four jobs at a time and supports date-range filtering and pagination; it does not download every historical result image at once.

## Credit pricing and Razorpay

The backend is authoritative for all prices. It accepts whole input/output image counts between 1 and 500 and calculates:

- Subtotal = output image count × ₹1.20; source/input images are not charged separately
- GST = 18% of subtotal
- Total payable = subtotal + GST, rounded to two decimals using half-up rounding

The checkout UI deliberately displays only image counts, subtotal, GST and total. It does not show per-image unit costs.

Before enabling the feature in a tenant deployment:
1. Configure valid Razorpay credentials in that tenant's existing payment settings.
2. Set backend PAYMENT_MODE=razorpay_test with test credentials for staging, or PAYMENT_MODE=razorpay_live with live credentials in production.
3. Configure the Razorpay webhook secret already used by the commerce webhook endpoint and subscribe to payment.captured and payment.failed.
4. Test a captured payment end-to-end in Razorpay Test mode before switching to Live mode.

A top-up order stores the server-calculated counts and total. The backend validates the HMAC order/payment signature and independently fetches the Razorpay payment to verify order ID, exact amount in paise, INR currency and captured status. The webhook path performs the same checks. Wallet balances are only updated after capture, using a locked purchase/wallet row and unique payment ID to prevent duplicate allocation. Failed, authorised-only, abandoned or amount-mismatched payments never add credits.

The purchase API returns HTTP 503 while PAYMENT_MODE is simulation or credentials/mode are not correctly configured. The normal storefront checkout mode is not changed by this feature.

## Privacy and in-house CAPTCHA

- Customer registration defaults both Virtual Try-On photo-processing and retailer-storage checkboxes to checked. The Create account button stays disabled until both remain checked.
- The registration API independently requires explicit boolean true for both consents. A browser cannot bypass the requirement by sending a modified request.
- Try-On guest/account consent can be reviewed and updated via the existing privacy endpoint. Original photos are retained only when the user has opted into retailer photo storage; otherwise the existing worker retention behavior removes originals after processing.
- Registration uses the existing Menmozhi arithmetic CAPTCHA endpoint and server-side challenge verifier. No third-party CAPTCHA script, API, site key or external verification service is used.

## Responsive design and motion

The primary Try-On action is labelled TryOn Now. Capture, Retake, Upload, Switch camera and Close camera have distinct visual states. The progress/results dialog is fixed to the viewport and centered; the celebration layer uses CSS stars, orbits, floating points and scanner lines. The prefers-reduced-motion setting disables the decorative animations. Desktop landscape keeps the major controls within a viewport-height workspace with internal scrolling; portrait/mobile stacks naturally with the primary action sticky near the bottom.

Public storefront product details keep a two-pane gallery/detail layout on desktop and tablet, and stack the gallery and information vertically on mobile. Dashboard product tables, image thumbnails and product action panels receive restrained card/border/spacing updates.

## Additive database change

Migration 0018_guest_tryon_credits creates only tryon_guest_sessions and tryon_credit_purchases, and adds image-credit balances to ai_credit_wallets plus count/reservation fields to tryon_jobs. It backfills legacy reserved units and historical view counts. It does not drop, rename, recreate or delete product, order, inventory, cart, customer or previous credit tables.

## Acceptance checklist

1. Open /kiosk signed out. Confirm browsing products and launching Try-On works without redirecting to Login.
2. On Kiosk, select Single View and Multiple Views. Confirm the Try-On screen starts with one front photo or all four front/back/left/right capture slots.
3. Start a guest, create a Try-On, return to Kiosk, choose New Visitor, and start another guest. Confirm the new guest cannot see the previous guest's history or credits; Super Admin/retailer admin history may show both jobs.
4. For Single View, capture/upload the front customer photo and select a catalogue or physical reference. Confirm the UI accepts one output. For Four Views, submit front/back/left/right photos and confirm four output jobs.
5. Confirm camera controls show the colored Capture, Retake, Switch camera and Close buttons and the primary action says TryOn Now.
6. Wait for job progress. Confirm the progress/result dialog is centered in desktop/tablet/mobile viewports, scanner/star decoration animates, and reduced-motion preference disables animation.
7. Confirm a customer account with existing legacy credits can still submit paid views without needing purchased input balances.
8. Use up the free allowance and existing assigned credits. Confirm the insufficient-credit dialog opens, prefills required input and output counts, and displays subtotal, GST and total only.
9. Change counts (including fractional values via a manually crafted API request). Confirm the server rejects fractional counts and values outside 1–500.
10. In Razorpay Test mode, purchase an image bundle. Verify exact amount, GST and counts. Confirm credits are not allocated until a captured payment is confirmed by the backend or webhook. Replay the same captured webhook and confirm no duplicate credits.
11. Test failed, cancelled and authorised-only (not captured) payments. Confirm no credits are added. Test a wrong amount, order ID, signature and reused payment ID; all must be rejected.
12. Confirm input and output balances are consumed separately and restored exactly once after a failed generation or unavailable queue.
13. On registration, both privacy options should be checked by default and required. Uncheck either and confirm the form cannot submit; send a direct API request with false/missing consent and confirm HTTP 400.
14. Confirm the registration arithmetic CAPTCHA is rendered from Menmozhi's own endpoint and is checked by the Menmozhi API without an external CAPTCHA provider.
15. Generate more than four previews. Confirm only four history thumbnails are loaded at a time; Apply date range, Clear, Previous and View more pagination.
16. Open a product detail from a PC, tablet and phone. Confirm no clipped actions; on mobile, image and all product details/actions stack vertically.
17. Confirm dashboard catalogue thumbnails, table rows, variant actions and edit forms remain usable at PC/tablet/mobile widths.

## Deployment

- Apply migration 0018_guest_tryon_credits only after the PR is merged through the protected deployment workflow. Take the normal pre-migration PostgreSQL backup.
- For guest cookie sessions, keep the API and storefront same-origin where possible. Do not widen CORS or cookie domain unnecessarily.
- Confirm APP_ENV=production so the guest cookie is Secure over HTTPS.
- Configure PAYMENT_MODE and Razorpay tenant credentials/webhook secret before testing purchases; no paid credit is created in simulation mode.
- Do not expose guest token values or environment-file contents in logs or support tickets.
