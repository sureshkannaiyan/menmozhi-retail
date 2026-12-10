# Retailer Razorpay configuration

Retailers can manage their own Razorpay account from **Billing & Payments → Retailer Razorpay configuration**. Staff accounts can manage the same account when they have the `billing.configure` permission; the default staff role includes this permission.

## Configure the account

1. Sign in using the retailer or authorised staff account and open **Billing & Payments**.
2. Choose **Demo / Test** or **Live** to match the Razorpay Key ID prefix.
3. Enter the retailer's Razorpay Key ID, Key Secret and Webhook Secret.
4. Save the configuration. The Key Secret and Webhook Secret are encrypted in the database and are never returned to the browser after saving.

In the Razorpay Dashboard, configure the webhook endpoint as:

```
https://YOUR-RETAIL-DOMAIN/api/v1/commerce/payments/webhook
```

Subscribe to the payment events used by the storefront checkout, including `payment.captured` and `payment.failed`.

## Tenant isolation and checkout

Credentials are stored under a tenant-specific setting key. A retailer administrator uses the retailer's own account ID; staff use the retailer ID assigned to their staff account (or the parent retailer link for older staff records). The API does not accept a tenant ID from the browser.

Storefront checkout resolves the seller from the product/customer tenant and uses only that retailer's credentials. The webhook handler loads the same retailer's webhook secret from the order's retailer ID. Menmozhi platform credentials are kept separate for platform subscriptions and AI-credit purchases. Missing production retailer credentials do not silently fall back to another retailer's account.

Staff access is controlled by `billing.configure`; removing that permission hides the Billing workspace and rejects the API request.
