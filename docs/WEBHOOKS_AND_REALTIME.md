# Webhooks and real-time events

All webhook URLs below are public HTTPS endpoints hosted by the FastAPI application. FastAPI remains the request API and webhook receiver; provider callbacks and browser event streams remove avoidable polling and synchronous delivery from business flows.

## Razorpay

Configure these separate webhook destinations in the relevant Razorpay account(s):

- Storefront orders: `POST https://YOUR_DOMAIN/api/v1/commerce/payments/webhook`
- Menmozhi service-credit purchases: `POST https://YOUR_DOMAIN/api/v1/billing/credits/webhook`

Use the exact webhook secret configured for each destination. Storefront payment events support `payment.captured` and `payment.failed`; also subscribe to `refund.processed` and `refund.failed` so refund/order state is reconciled asynchronously when the matching local refund exists. The Menmozhi purchase endpoint credits the retailer wallet only after a captured-payment event is validated. The in-app checkout signature verification remains as an immediate confirmation/fallback; the signed webhook is the asynchronous reconciliation source. See [Razorpay refund webhook events](https://github.com/razorpay/markdown-docs/blob/master/webhooks/refunds.md) and [Meta webhook payload validation](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/).

## Meta WhatsApp Cloud API

Configure the callback URL as `https://YOUR_DOMAIN/api/v1/webhooks/whatsapp`. Set the verify token and app secret in the backend environment:

- `WHATSAPP_VERIFY_TOKEN`
- `WHATSAPP_APP_SECRET`

Subscribe the WhatsApp application to the `messages` webhook field. Delivery/read/failure status callbacks are correlated to stored provider message IDs. Incoming text, interactive and media-caption messages are stored as CRM communication history and create/update a WhatsApp-sourced lead. Media files are not downloaded by this callback.

## Event ledger

Verified provider events are recorded in PostgreSQL `webhook_events`, keyed by provider and provider event ID. Payload bodies are not persisted; a SHA-256 digest is stored instead. This avoids retaining unnecessary payment/customer data while allowing duplicate delivery detection.

## Server-Sent Events

Authenticated browsers can consume:

- `GET /api/v1/tryon/jobs/{job_id}/events`
- `GET /api/v1/commerce/admin/notifications/events`
- `GET /api/v1/operations/live/events`

SSE uses the existing Valkey connection and carries no bearer token in the URL. Clients send the normal Authorization header. PostgreSQL remains the source of truth; reconnecting clients can fetch the regular status/list endpoints to recover any event missed while disconnected.

## Worker requirement

RQ workers must run with the same `VALKEY_URL` and `DATABASE_URL` as the API. Notification sending now runs on the `notifications` queue. Try-On jobs remain on the `tryon` queue. Ensure the production worker listens to `notifications`, `tryon`, and `default` queues (the repository's `python -m app.worker` does so) and has the same environment variables/storage access as the API. For a non-Docker VPS, use `deploy/menmozhi-retail-worker.service.example` as a starting point for a separate systemd unit. Set its OS user, release directory, virtualenv and shared `.env` path to exactly match your API deployment, then enable/restart it after deployment. The worker enables the RQ scheduler so notification retries can run.

SMTP does not provide delivery webhooks. Email is queued asynchronously with RQ retries, but final delivery/bounce callbacks require an email provider that exposes webhooks. Outbound WhatsApp accepted/sent states are updated later from Meta delivery callbacks.
