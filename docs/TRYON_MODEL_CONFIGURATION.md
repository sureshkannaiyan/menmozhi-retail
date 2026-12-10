# Virtual Try-On provider configuration

## Platform-wide selection

Super Admin selects the active provider in **Billing & Payments → Virtual Try-On model provider**. The selection is stored in the `business_settings` table as a provider identifier only. It applies globally to customer accounts, retailer/admin accounts, staff accounts, and kiosk sessions because every job is processed by the same background worker.

The current default remains the existing GPT Image implementation.

## API keys and environment

Provider keys are read from the backend process environment (normally the server's `backend/.env`). They are not saved to the database, frontend, job history, or API responses.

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
```

After adding or rotating an API key, restart both the FastAPI service and the RQ Virtual Try-On worker. The Super Admin dashboard reports whether a key is present; it never displays the key. A provider cannot be selected until its key is configured.

## Provider adapters

- GPT Image preserves the existing OpenAI image-edit request flow.
- GenLook uses its documented multipart `POST /try-on` flow and polls `GET /generations/{id}` until the result is ready. Its API accepts person/product file fields and returns a temporary result URL. See https://genlook.app/docs/tryon-api/endpoints/create-try-on and https://genlook.app/docs/tryon-api/endpoints/generation-status.
- Pruna AI uses the documented `POST /v1/files` upload flow followed by `POST /v1/predictions` with `Model: p-image-try-on`, then downloads the completed output. See https://docs.pruna.ai/en/stable/docs_pruna_endpoints/performance_models/p-image-try-on.html and https://docs.api.pruna.ai/guides/quickstart.

## Compatibility and limitations

All providers return generated image bytes to the existing output storage, watermark, job completion and credit-settlement pipeline. Billing reservations, quotas, refunds and result URLs remain application-managed.

Pruna documents support for apparel and selected accessories including necklaces, rings, earrings and single wristwear. It does not document support for eyewear, handheld items, or stacked wristwear; footwear and some accessory placement are less reliable. See the Pruna model's supported-category and limitations sections.

GenLook crops person images supplied by file key to a 4:5 region. Its output retention URLs are temporary, so the worker downloads and stores each completed result immediately.

Provider selection is global, not per retailer. Provider/model identity is returned only from Super Admin configuration endpoints; normal try-on status, SSE and history payloads do not expose it.

## Validation note

CI and mocked tests validate the application's integration shape. Live requests are not tested unless valid vendor API keys are supplied in the server environment; no API secrets belong in source control.
