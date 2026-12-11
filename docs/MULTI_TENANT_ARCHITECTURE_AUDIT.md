# Multi-Tenant SaaS Architecture Audit and Migration Plan

**Audit date:** 12 December 2026  
**Repository:** `sureshkannaiyan/menmozhi-retail`  
**Audited baseline:** `main` at `8566b760d263cf5a7246f3c04249e48b60e0a313`  
**Current Alembic head:** `0023_buyer_gst_refund_audit`

## 1. Executive assessment

The current application has **partial retailer ownership**, but it is not yet a safely isolated multi-tenant SaaS marketplace.

The existing design uses retailer user IDs as tenant-like identifiers. That is useful groundwork, but several resources and API paths are still global or explicitly designed for a single-showroom deployment. Simply adding a tenant selector to the frontend would not provide data isolation.

The recommended direction is a shared application and shared PostgreSQL database with **logical tenant isolation enforced in the backend**. Every retailer will have a canonical tenant record. Tenant-owned data will reference that record, and every read or write will resolve and enforce the tenant on the server.

This audit is documentation only. It does not change application behavior or the production database.

## 2. What already exists

The schema and API already provide some reusable foundations:

- `users.retailer_id` and `users.parent_user_id` associate retailers, staff and some customer accounts.
- `branches.retailer_id`, `products.retailer_id` and `retail_orders.retailer_id` attribute branches, products and orders to retailer user IDs.
- Checkout resolves a seller ID from the products in the cart and rejects a cart that contains products from more than one retailer.
- Retailer Razorpay credentials are encrypted and stored using a namespaced BusinessSetting key such as `retailer_razorpay:<retailer-id>`.
- Staff accounts created by a retailer are linked through parent and retailer user IDs.
- Product images are stored as UUID-named files and related to product records; the file store can remain shared while product authorization is tenant-scoped.

These features should be preserved and migrated, not rewritten without reason.

## 3. Main isolation gaps

### 3.1 No canonical tenant registry

There is no `Tenant` model or tenant registry table. The retailer's user row currently acts as the tenant identifier. This couples business identity, authentication and tenant ownership, and makes domain mapping, tenant status, subscription lifecycle and tenant-level settings difficult to model cleanly.

### 3.2 Catalogue and product management

- `require_product_owner()` currently returns without enforcing product ownership. Its code comment states that product visibility is shared for a single-showroom deployment.
- The authenticated product-list query does not consistently add a retailer ownership filter.
- Category list/create/update operations use the global Category table.
- SKU and barcode validation is global across all products and variants.
- Category slugs are globally unique.

As a result, the catalogue API is not a suitable tenant boundary. Product, variant and category access must be scoped by tenant before it is safe to onboard independent retailers.

### 3.3 Public storefront

The current storefront API has no tenant context:

- `GET /storefront/config` reads all BusinessSetting rows and returns the shared business profile and branding.
- `GET /storefront/branches` returns active branches globally.
- `GET /storefront/categories` returns active categories globally.
- `GET /storefront/products` returns all published and approved products without a tenant filter.
- Product detail lookup is by product ID, not by a resolved tenant plus product ID.

The React storefront calls these shared endpoints and currently has no store slug or resolved tenant context.

### 3.4 Business and checkout settings

Business profile, storefront branding, homepage settings, shipping fee and COD configuration are stored in globally keyed BusinessSetting rows. The table has a globally unique `key`, so it cannot safely hold the same setting key for many tenants.

Retailer Razorpay configuration is already namespaced by retailer ID, but it is still stored in the global settings table. Checkout also reads global commerce and business-profile settings. Those values must become tenant-specific, while Menmozhi platform settings remain platform-wide.

### 3.5 Accounts and staff

The account-directory query explicitly allows retailer and staff users to view the global account directory (except Super Admin accounts). The account scope helper also treats any non-Super-Admin account as visible to a retailer/staff viewer. This is not tenant isolation.

Staff account creation has retailer/parent linking, but all account operations need a canonical tenant check. Branch assignment should remain a separate restriction inside the tenant.

### 3.6 Orders and notifications

Orders already have a retailer user ID, and the latest order visibility fix is deployed. However:

- Tenant ownership is still inferred from user IDs and legacy product/customer/branch relationships.
- The notification API reads OrderNotification rows globally and calculates a global unread count.
- Marking a notification read looks up the notification by ID without first verifying the associated order belongs to the current retailer.
- The notification event stream uses one shared Redis channel.

Notifications must be joined to their order and filtered by tenant. Realtime events must also be tenant-scoped.

### 3.7 CRM, analytics and Try-On

- CRM leads, activities, templates, automation rules and communication logs do not carry a tenant ID, and the CRM API does not consistently filter records by retailer.
- Analytics and report queries aggregate shared order, customer and Try-On data; they need an explicit tenant filter for retailer-facing reports.
- Try-On jobs are linked to shoppers and optional products, not to a canonical tenant. Some credit operations infer ownership from user links, and admin overview metrics are global.
- Retailer AI credit subscriptions and credit wallets are attached to owner user IDs. They should be mapped to tenant ownership without losing transaction history.
- Global platform AI pricing and Menmozhi platform billing should remain platform-level settings, not be copied into each retailer's private configuration.

### 3.8 Global uniqueness constraints

Several identifiers are globally unique today, including branch codes, category slugs, product SKUs and barcodes, and product-variant SKUs/barcodes. Independent retailers commonly reuse these identifiers. The schema and validators need tenant-scoped uniqueness such as `(tenant_id, sku)`, while internal UUIDs remain globally unique.

Order and invoice numbering policy should also be reviewed. Globally unique numbers can technically work, but tenant-specific invoice sequences are usually more useful for retailers.

### 3.9 Repeated commerce route definitions

`backend/app/api/commerce.py` contains repeated definitions and route registrations for checkout, notifications and order-list helpers. Before the tenant conversion, consolidate these into one implementation per route. Otherwise, duplicate route registration can make it difficult to know which implementation serves a request and can cause a fix to be applied to an inactive copy.

## 4. Recommended target data model

Use a canonical tenant ID rather than continuing to propagate retailer user IDs.

### Core tenant records

**Tenant**
- `id` (UUID/string primary key)
- `slug` (unique public storefront identifier)
- `name`
- `owner_user_id`
- `status` (active, suspended, onboarding, closed)
- `currency`, `timezone`
- created/updated timestamps

**TenantDomain**
- `id`
- `tenant_id`
- `domain` (unique, normalized hostname)
- `is_primary`
- `verified_at`
- created timestamp

**TenantSetting**
- `tenant_id`
- `key`
- `value`
- updated timestamp
- unique constraint on `(tenant_id, key)`

Keep platform-wide settings in a separate platform settings scope. Do not use a tenant-supplied ID as proof of access.

### Tenant-owned data

Add a canonical `tenant_id` to the relevant records, including:

- retailer/staff membership (customers remain global identities and can shop at multiple tenants)
- categories, products and branches
- shopping carts and retailer checkout context
- retail orders and order notifications
- CRM leads, activities, templates, automations and communication logs
- Try-On jobs and tenant-owned AI credit/subscription records

Rows that naturally belong to a parent record, such as order items, payments, refunds, invoices, product images and inventory, can be scoped through their parent order or product where appropriate. Add a direct tenant ID only where it improves query safety or operational reporting.

### Account model

For the first multi-tenant release, retailer owners and their staff should resolve to one tenant. Customers should remain global user identities so one customer can buy from multiple stores. Their orders, cart context and customer-to-store relationship must be tenant-aware.

A future multi-tenant employee membership model can use a `TenantMembership` join table if one staff identity needs access to several retailer tenants. Do not simulate that with a client-controlled tenant ID.

### Tenant-specific payments and subscription

- Move retailer Razorpay credentials into a tenant-owned payment-account record, preserving the existing encryption and secret-redaction rules.
- Keep Menmozhi's platform Razorpay account separate.
- Add a SaaS tenant subscription/plan model for the marketplace itself. Keep it distinct from the existing AI-image-credit subscription.
- Give each tenant its own COD, shipping, currency, invoice supplier snapshot, branding and homepage settings.

## 5. Tenant resolution and API contract

### Initial storefront URL strategy

Start with path-based storefront slugs, for example:

- `/shop/andal-silks`
- `/shop/sri-textiles`
- `/shop/fashion-world`

This allows an MVP without requiring DNS changes for every retailer. Add verified custom-domain mapping through TenantDomain in a later phase.

The API should resolve the slug/domain to a Tenant record. The resulting tenant context is server-derived and applied to every catalogue, branch, configuration, cart and checkout query. The browser must never be trusted to assert another retailer's tenant ID.

For authenticated retailer/staff APIs, the server derives tenant context from the authenticated membership. Super Admin may select a tenant through a privileged, audited tenant context.

### Required API changes

- Storefront config, categories, branches, product list and product detail: resolve tenant and filter by it.
- Product/category CRUD, inventory, approvals and image management: verify every referenced record belongs to the authenticated tenant.
- Cart and checkout: bind cart items to one tenant, verify the products belong to that tenant and load that tenant's commerce/payment settings.
- Orders: use `tenant_id` as the primary filter for lists, details, export, history and status updates.
- Notifications: scope list, unread count, read actions and Redis/SSE events through the order's tenant.
- Users and branches: limit retailer/staff directory and branch access to the caller's tenant.
- CRM, analytics, reports and Try-On admin: tenant-scope all reads, writes and aggregate queries.
- Billing/AI credits: tenant-scope retailer balances, purchases and subscriptions; leave platform billing global.

## 6. Safe migration strategy

Do not replace the existing retailer ID columns in one destructive migration. Add tenant identifiers first, backfill them, switch API reads/writes, verify isolation, and only then deprecate the legacy fields.

### Backfill rules

1. Create one Tenant for every existing user whose role is `admin`.
2. Link each retailer owner to its Tenant.
3. Link staff accounts through existing `retailer_id` or `parent_user_id`, but only when that reference resolves to an existing retailer owner.
4. Map branches and products from their existing `retailer_id`.
5. Map orders from their existing retailer ownership. For legacy orders with no retailer ID, infer ownership only when the linked order items/products identify exactly one tenant.
6. Keep customers as global identities; do not permanently assign a customer to only one tenant based on their first purchase.
7. Map namespaced Razorpay settings to the tenant associated with the retailer ID. Preserve encrypted values and test/live mode.
8. Treat global categories and products with a NULL retailer ID as shared/unassigned legacy data. Do not expose them to every tenant by default. Use an explicit tenant-product sharing relationship or a reviewed assignment.
9. Leave ambiguous or orphaned records in a migration report for manual reconciliation. Never guess a tenant from the first retailer account.

The current `0020_retailer_ownership_ai_billing` migration only infers some legacy staff/customer and branch ownership when exactly one retailer account exists. That behavior is not sufficient for a database containing multiple retailers; the new migration must report unresolved ownership instead of silently attaching it to an arbitrary tenant.

### Migration rollout

- Take and verify a PostgreSQL backup before migration.
- Run a read-only preflight report showing retailer accounts, orphaned users, shared products/categories, NULL-owned branches, and orders whose products span tenants or have no provable owner.
- Add new tenant tables and nullable tenant columns while retaining legacy columns.
- Backfill and compare counts, ownership mappings and financial totals.
- Add tenant-aware unique indexes only after checking for per-tenant duplicate SKUs/codes.
- Deploy tenant-scoped API behavior behind a controlled rollout.
- Verify tenant isolation with at least three test tenants before enabling external onboarding.

## 7. Test and acceptance matrix

Every test should use at least Tenant A, Tenant B and Super Admin. Verify both positive access and deliberate cross-tenant denial.

| Area | Tenant A | Tenant B | Super Admin |
|---|---|---|---|
| Storefront products/categories | A only | B only | Platform/selected tenant |
| Branding and commerce settings | A only | B only | Manage all |
| Branches and inventory | A only | B only | Manage all |
| Staff/customer directory | A only | B only | Global |
| Cart and checkout | A products only | B products only | No tenant bypass |
| Orders and invoices | A only | B only | Global |
| Notifications and realtime | A only | B only | Global/audited |
| CRM and communications | A only | B only | Global/audited |
| Reports and Try-On usage | A only | B only | Global/audited |
| Razorpay and credit balances | A account | B account | Platform controls |

Also test that a customer can buy from Tenant A and Tenant B using the same global customer login, while each order and payment remains attached to the correct tenant.

## 8. Recommended delivery phases

**Phase 0 – Audit and design (this document)**
- Record current gaps, tenant model, backfill policy and acceptance tests.

**Phase 1 – Tenant registry and data migration**
- Add Tenant, TenantDomain, TenantSetting and tenant membership context.
- Add nullable tenant IDs and a deterministic, reportable backfill.
- Preserve all legacy identifiers and financial history.

**Phase 2 – Catalogue and storefront isolation**
- Tenant-scoped categories, products, branches, inventory, branding and storefront URL resolution.
- Tenant-aware SKU/barcode/code uniqueness.
- Enforce product ownership on all CRUD and media routes.

**Phase 3 – Cart, checkout, payments and orders**
- Tenant-specific cart and checkout context.
- Tenant Razorpay configuration and invoice/business identity.
- Tenant-scoped order, refund, history and notification workflows.

**Phase 4 – CRM, analytics, Try-On and SaaS billing**
- Tenant isolation for leads, communications, reports, Try-On jobs and credits.
- Tenant subscription plans, usage limits and platform billing controls.

**Phase 5 – Custom domains and onboarding**
- Domain verification, retailer self-onboarding, tenant provisioning, suspension/reactivation and operational monitoring.

## 9. Delivery and deployment constraints

- Continue from latest `main` for every implementation branch.
- Use small, reviewable feature branches and PRs.
- Run backend tests, frontend production build, migration checks and tenant-isolation integration tests.
- Never merge or deploy without explicit approval.
- The production migration must be backward-compatible, backed up and reversible where practical; data backfills must be idempotent.
