# Public Storefront, Kiosk and Visitor Analytics

## What changed

- Public root routes now render the existing retailer storefront and published catalogue. The business profile, branding, currency and catalogue are still resolved from the active deployment's existing storefront APIs; the application does not hard-code a retailer by hostname.
- `/login` is the explicit sign-in route. Customer sign-in returns to the public storefront; authenticated administrators continue to see the retail dashboard. Unauthenticated checkout and order-history routes prompt for sign-in while retaining their current URL.
- `/kiosk` provides a live-camera showroom screen, scrollable product strip/rail, selected product price/SKU/details, variant selection, Add to Cart and Buy Now. The layout uses a product rail + camera + item panel on landscape monitors, and a horizontal product strip + camera + details stack on portrait displays.
- Virtual Try-On keeps the existing consent, job reservation, worker, SSE progress, quota, results, watermark and history endpoints. The redesigned view adds a catalogue product strip, landscape selector rail, persistent inline camera preview, product information, Add to Cart/Buy Now, one/four-view capture and result share/download/retry. A compressed physical-product image selected in Kiosk Mode is passed to the Try-On page through session storage and removed immediately after handoff.
- Successful login sessions now save `device_type` (`desktop`, `mobile`, `tablet`, `smart_tv`, `kiosk`) and an explicit `ended_at` timestamp. Device type is inferred from User-Agent plus a kiosk-mode hint. Existing session rows are backfilled from their stored device name and User-Agent.
- `Visitors Trend` is available to Super Admin and retailer Admin only. It reports session trend, unique users, active sessions, device breakdown, login/last-seen/logout times, duration and source IP. Customer, staff and manager accounts cannot access IP details through the endpoint.

## Database safety

Migration `0017_session_device_analytics` is additive. It adds `user_sessions.device_type`, `user_sessions.ended_at` and two indexes, then backfills the new device classification using existing session metadata. It does not drop, rename, recreate or rewrite existing business/product/order/cart/inventory/billing tables. Downgrade removes only the two new columns and their indexes.

## IP address handling

The API records the peer address as exposed by ASGI's `request.client.host`. In production, the application should be reachable only through the configured reverse proxy (Caddy on the local host in the current deployment). Keep Uvicorn's forwarded-header trust list restricted to that trusted proxy; do not set trusted forwarded IPs to `*` on a public listener. Do not read arbitrary browser-supplied `X-Forwarded-For` or `X-Real-IP` values in application code. Access to IP details is limited to Super Admin and retailer Admin.

Visitor Trend currently reports authenticated successful login sessions, not anonymous page impressions. A session's duration is computed from the explicit end time when available, otherwise its last heartbeat; active sessions use the current time. A logout from a browser with a session ID closes only that browser's session. Password reset and account disable continue to revoke all sessions.

## Deployment verification

After merge/deployment, run on the VPS:

```bash
sudo systemctl status menmozhi-retail --no-pager
sudo systemctl status menmozhi-retail-worker --no-pager
curl -i http://127.0.0.1:8000/healthz
curl -i http://127.0.0.1:8000/readyz
curl -i 'http://127.0.0.1:8000/api/v1/storefront/config'
curl -i 'http://127.0.0.1:8000/api/v1/storefront/products?page=1&page_size=1'
```

Confirm the deployment release SHA and that Alembic reports `0017_session_device_analytics` as current. On the current retail deployment, the persistent environment file is usually linked from each release as `backend/.env`; verify the active symlink and systemd WorkingDirectory before changing any configuration.

## Acceptance checks

### Public storefront and shopping
1. Visit the public root URL while signed out. Confirm the landing page and published products load; no login form should cover the root page.
2. Repeat on each hostname used by a separate retailer deployment (for example, retail.menmozhi.com and erush.in). Confirm the business name, logo, prices and products match that deployment's existing settings.
3. Open a product information icon. Confirm name, price, description and SKU.
4. Add a simple product to cart. Confirm the cart count updates and the selected item is still in cart after navigation.
5. Buy Now. Confirm checkout requires sign-in when signed out and opens Checkout for an authenticated customer.
6. For a product with variants, confirm a variant must be selected and the variant SKU/price are carried to the cart.

### Kiosk and camera
1. Open `/kiosk` on a landscape monitor. Confirm the left product rail, central camera panel and right product details/purchase panel.
2. Open `/kiosk` on a portrait tablet/mobile. Confirm the horizontal product strip, central portrait camera preview and details below it.
3. Grant camera permission. Confirm the live feed appears in the central camera stage; switch between available cameras and stop camera.
4. Deny camera permission. Confirm a clear error appears and catalogue browsing/cart remain available.
5. Select another product. Confirm selected state, product image, price, SKU and details all update.
6. Add to Cart and Buy Now. Confirm normal stock and variant validation.
7. Select Use Physical Product, upload a reference image and press Try-On. Confirm the image arrives as the garment reference on the Try-On page without being saved permanently in localStorage.

### Virtual Try-On
1. Launch Try-On from a catalogue product. Confirm the product is preselected and the product reference remains visible beside the camera stage.
2. Select Single View. Upload/capture the front customer photo and generate one result.
3. Select Four Views. Upload/capture front, back, left and right customer photos; generation should reserve four views and display four outputs.
4. Try to submit without all required views. Confirm the UI blocks submission.
5. Use webcam capture, switch camera and close the camera. Confirm the four view uploads and physical-garment upload remain usable.
6. Confirm the centered progress/result dialog appears, can be closed, and the generated image is shown with Menmozhi watermark.
7. Download and share a generated image; use Try Again and confirm the form can generate another job.
8. Open generation history and confirm status, date and result thumbnails are displayed.

### Visitor Trend
1. Sign in as Super Admin. Confirm Visitors Trend appears in the left sidebar.
2. Sign in as retailer Admin. Confirm Visitors Trend appears and date/device filters work.
3. Sign in as customer, staff/end_user and manager. Confirm the menu is not shown and direct `GET /api/v1/analytics/visitors` returns HTTP 403.
4. Log in once on a desktop and once on a mobile/tablet/browser kiosk. Confirm each login creates a separate session with the correct device type and IP.
5. Refresh a signed-in browser and leave it active. Confirm its own session heartbeat and duration update without changing another device's session.
6. Log out one browser. Confirm only that browser's session gets an end time; other active devices remain active.
7. Reset a password or disable an account in a controlled test. Confirm all its sessions are revoked and have end timestamps.
8. Confirm visitor totals and unique-user totals remain consistent across pagination and device filters.

## Browser and environment caveats

- Camera access requires HTTPS (or localhost) and an explicit browser permission. Smart-TV browser camera support varies by manufacturer; use a supported external USB camera if no built-in camera is exposed.
- The browser cannot reliably infer kiosk/TV type from every vendor User-Agent. Kiosk routes send an explicit device-mode hint; other devices are classified from User-Agent and can fall back to desktop.
- Live OpenAI image generation and visual quality must be validated with real sample photos and products. Unit/CI checks do not invoke paid image-generation requests.
- This release adds authenticated-session analytics. It does not collect anonymous browsing events or raw camera frames.
