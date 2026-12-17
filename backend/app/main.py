import logging
import time
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from sqlalchemy import text
from redis import Redis

from app.core.config import settings
from app.core.database import engine
from app.api.routes import router
from app.api.catalog import router as catalog_router
from app.api.storefront import router as storefront_router
from app.api.tryon import router as tryon_router
from app.api.tryon_provider import router as tryon_provider_router
from app.api.commerce import router as commerce_router
from app.api.crm import router as crm_router
from app.api.analytics import router as analytics_router
from app.api.reviews import router as reviews_router
from app.api.service_reviews import router as service_reviews_router
from app.api.billing import router as billing_router
from app.api.webhooks import router as webhooks_router
from app.api.marketplace import router as marketplace_router
from app.api.marketplace_feed import router as marketplace_feed_router
from app.api.marketplace_finance import router as marketplace_finance_router
from app.api.retailer_subscriptions import router as retailer_subscriptions_router
from app.services.bootstrap import bootstrap
from app.core.storage import PRODUCT_UPLOADS

logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("menmozhi.api")

@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.APP_ENV.lower() == "production":
        weak = settings.SECRET_KEY in ("unsafe-development-key-change-me", "replace-with-a-long-random-secret") or len(settings.SECRET_KEY) < 32
        if weak:
            raise RuntimeError("Production requires a strong SECRET_KEY of at least 32 characters")
        if settings.ADMIN_PASSWORD == "ChangeThis-Immediately-123!":
            raise RuntimeError("Replace the bootstrap ADMIN_PASSWORD before production deployment")
        if "*" in settings.cors_list:
            raise RuntimeError("Wildcard CORS is not permitted in production")
    bootstrap()
    yield
    engine.dispose()

app = FastAPI(title=settings.APP_NAME, version="0.2.0", lifespan=lifespan,
              docs_url="/docs" if settings.APP_ENV.lower() != "production" else None,
              redoc_url=None)

app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list,
                   allow_credentials=True, allow_methods=["GET","POST","PUT","PATCH","DELETE","OPTIONS"],
                   allow_headers=["Authorization","Content-Type","Idempotency-Key","X-Request-ID","X-Session-ID","X-Device-Type","X-Device-Mode","X-Device-Name"])

@app.middleware("http")
async def security_observability(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Unhandled request exception request_id=%s path=%s", request_id, request.url.path)
        response = JSONResponse(status_code=500, content={"detail":"Internal server error","request_id":request_id})
    elapsed_ms = round((time.perf_counter()-started)*1000, 2)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    if settings.APP_ENV.lower() == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    logger.info("request method=%s path=%s status=%s duration_ms=%s request_id=%s",
                request.method, request.url.path, response.status_code, elapsed_ms, request_id)
    return response

app.include_router(router, prefix=settings.API_V1_PREFIX)
app.include_router(catalog_router, prefix=settings.API_V1_PREFIX)
app.include_router(storefront_router, prefix=settings.API_V1_PREFIX)
app.include_router(tryon_router, prefix=settings.API_V1_PREFIX)
app.include_router(tryon_provider_router, prefix=settings.API_V1_PREFIX)
app.include_router(commerce_router, prefix=settings.API_V1_PREFIX)
app.include_router(crm_router, prefix=settings.API_V1_PREFIX)
app.include_router(analytics_router, prefix=settings.API_V1_PREFIX)
app.include_router(reviews_router, prefix=settings.API_V1_PREFIX)
app.include_router(service_reviews_router, prefix=settings.API_V1_PREFIX)
app.include_router(billing_router, prefix=settings.API_V1_PREFIX)
app.include_router(webhooks_router, prefix=settings.API_V1_PREFIX)
app.include_router(marketplace_router, prefix=settings.API_V1_PREFIX)
app.include_router(marketplace_feed_router, prefix=settings.API_V1_PREFIX)
app.include_router(marketplace_finance_router, prefix=settings.API_V1_PREFIX)
app.include_router(retailer_subscriptions_router, prefix=settings.API_V1_PREFIX)

PRODUCT_UPLOADS.mkdir(parents=True, exist_ok=True)
app.mount("/uploads/products", StaticFiles(directory=str(PRODUCT_UPLOADS)), name="product-uploads")

@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status":"ok"}

@app.get("/readyz", include_in_schema=False)
def readyz():
    checks = {}
    try:
        with engine.connect() as conn: conn.execute(text("SELECT 1"))
        checks["postgresql"] = "ok"
    except Exception:
        checks["postgresql"] = "error"
    try:
        Redis.from_url(settings.VALKEY_URL, socket_connect_timeout=2).ping()
        checks["valkey"] = "ok"
    except Exception:
        checks["valkey"] = "error"
    ready = all(v == "ok" for v in checks.values())
    return JSONResponse(status_code=200 if ready else 503,
                        content={"status":"ready" if ready else "not_ready","checks":checks})
