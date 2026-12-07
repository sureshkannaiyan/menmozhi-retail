# Super Admin access, AI credits and Virtual Try-On

## Configure the platform Super Admin

The application seeds `ADMIN_EMAIL` as an Admin account. It does not assume that the seeded Admin is also the platform Super Admin.

To designate an existing account as Super Admin, set the following in the backend `.env` file:

```dotenv
SUPER_ADMIN_EMAIL=contact@menmozhi.com
```

The API runs the bootstrap routine at startup. It promotes only the existing account matching this explicitly configured email to the `super_admin` role. It does not create a new account or change passwords. After the API restart, sign out and sign back in so the dashboard refreshes the role. Do not set this variable to a retailer customer's email.

Super Admin credit allocations are platform allocations and do not debit the Super Admin's own AI-credit wallet. Retailer Admin and authorised staff allocations to customers are transfers from the retailer's AI-credit wallet, so a retailer with a zero balance must first receive credits from the Super Admin.

## Image model

The default image editing model is `gpt-image-2.6-sunburst`. Existing deployments should set `OPENAI_IMAGE_MODEL` to a currently supported image model explicitly in their backend `.env` file. The worker reads this value at startup.

## Virtual Try-On modes and history

The Try-On interface supports either one front-view output or four independently generated outputs (front, back, left and right). Each selected angle needs its own uploaded or webcam-captured customer image. The backend accepts only those two output sets.

Try-On history is paginated. Super Admin and retailer Admin accounts can review jobs across their dedicated deployment; customers and other roles see only their own jobs. Result downloads continue to use the authenticated result endpoints. Generated images receive a small Menmozhi Technologies wordmark after the image edit has completed.
