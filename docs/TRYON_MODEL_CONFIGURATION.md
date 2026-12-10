# Virtual Try-On provider configuration

## Platform-wide selection

Super Admin selects the active provider in **Billing & Payments → Virtual Try-On model provider**. The selection is stored in the `business_settings` table as a provider identifier only. It applies globally to customer accounts, retailer/admin accounts, staff accounts, and kiosk sessions because every job is processed by the same background worker.

The current default remains the existing GPT Image implementation.

## API keys and environment

Super Admin can add, rotate, or remove provider API keys in **Billing & Payments → Virtual Try-On model provider**. Keys entered there are encrypted with Fernet before they are saved in the existing `business_settings` record. The plaintext key is never returned by the API, shown after saving, written to logs, or exposed to retailer/staff/customer/kiosk users.

Dashboard-managed credentials take precedence over the matching environment variable. If no dashboard key is saved, the application continues to use the server environment key, preserving existing deployments.

```dotenv
OPENAI_API_KEY=
OPENAI_IMAGE_MODEL=gpt-image-2.6-sunburst
OPENAI_TIMEOUT_SECONDS=150
OPENAI_MAX_RETRIES=1

GENLOOK_API_KEY=
GENLOOK_API_BASE_URL=https://api.genlook.app/tryon/v1
GENLOOK_TIMEOUT_SECONDS=150

PRUNA_API_KEY=
PRUNA_API_BASE_URL=https://api.pruna.ai
PRUNA_MODEL=p-image-try-on
PRUNA_TIMEOUT_SECONDS=150

# Google Cloud Gemini platform / Vertex AI (Nano Banana 3)
# Prefer encrypted dashboard credentials; env vars are supported as a fallback.
GEMINI_NANO_BANANA_3_CREDENTIALS_JSON=
GEMINI_NANO_BANANA_3_PROJECT_ID=

# Generate once with:
# python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
AI_CREDENTIALS_ENCRYPTION_KEY=
```

Set `AI_CREDENTIALS_ENCRYPTION_KEY` in the production backend `.env` before saving any keys from the dashboard. Restart both FastAPI and the RQ Virtual Try-On worker after changing this encryption setting. Back up the encryption key securely and keep it stable: losing or rotating it without re-encrypting saved credentials makes those credentials unrecoverable. The dashboard only shows whether a provider key is configured and whether its source is the dashboard or environment. A provider cannot be selected until its credential can be read by the backend.

## Provider adapters

- GPT Image preserves the existing OpenAI image-edit request flow.
- GenLook uses its documented multipart `POST /try-on` flow and polls `GET /generations/{id}` until the result is ready. Its API accepts person/product file fields and returns a temporary result URL. See https://genlook.app/docs/tryon-api/endpoints/create-try-on and https://genlook.app/docs/tryon-api/endpoints/generation-status.
- Pruna AI uses the documented `POST /v1/files` upload flow followed by `POST /v1/predictions` with `Model: p-image-try-on`, then downloads the completed output. See https://docs.pruna.ai/en/stable/docs_pruna_endpoints/performance_models/p-image-try-on.html and https://docs.api.pruna.ai/guides/quickstart.
- Google Gemini Nano Banana 3 uses model ID `gemini-nano-banana-3` through the Gemini platform (Vertex AI) global endpoint. It accepts a Google Cloud service-account JSON credential encrypted by the Super Admin credential store; an API Studio key is not supported for this model. The project must have billing and the Gemini platform API enabled, and the service account needs `roles/aiplatform.user` and `roles/serviceusage.serviceUsageConsumer`. The adapter sends the customer and garment as image parts and returns inline image bytes into the existing watermark, storage, job and credit-settlement flow. See https://docs.cloud.google.com/gemini/platform/models/guides/gemini-nano-banana-3 and https://googleapis.github.io/python-genai/.

## Compatibility and limitations

All providers return generated image bytes to the existing output storage, watermark, job completion and credit-settlement pipeline. Billing reservations, quotas, refunds and result URLs remain application-managed.

Pruna documents support for apparel and selected accessories including necklaces, rings, earrings and single wristwear. It does not document support for eyewear, handheld items, or stacked wristwear; footwear and some accessory placement are less reliable. See the Pruna model's supported-category and limitations sections.

GenLook crops person images supplied by file key to a 4:5 region. Its output retention URLs are temporary, so the worker downloads and stores each completed result immediately.

Provider selection is global, not per retailer. Provider/model identity is returned only from Super Admin configuration endpoints; normal try-on status, SSE and history payloads do not expose it.

## Validation note

CI and mocked tests validate the application's integration shape. Live requests are not tested unless valid vendor API keys are supplied in the server environment; no API secrets belong in source control.
