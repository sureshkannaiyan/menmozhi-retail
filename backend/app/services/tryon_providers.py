"""Server-side adapters for the platform-wide Virtual Try-On provider.

Only the provider identifier is stored in business_settings. Provider API keys are
read exclusively from backend environment variables and are never persisted.
"""
from __future__ import annotations

import json
import mimetypes
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import requests
from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session
from PIL import Image

from app.core.config import settings
from app.models import BusinessSetting
from app.services.tryon_prompts import build_tryon_prompt


PROVIDERS = {
    "gpt": {"label": "GPT Image", "model": settings.OPENAI_IMAGE_MODEL},
    "genlook": {"label": "GenLook AI", "model": "GenLook Try-On API"},
    "pruna": {"label": "Pruna AI", "model": settings.PRUNA_MODEL},
}
PROVIDER_SETTING_KEY = "tryon_provider"


def provider_is_configured(provider: str) -> bool:
    if provider == "gpt":
        return bool(settings.OPENAI_API_KEY.strip())
    if provider == "genlook":
        return bool(settings.GENLOOK_API_KEY.strip())
    if provider == "pruna":
        return bool(settings.PRUNA_API_KEY.strip())
    return False


def provider_details(provider: str) -> dict:
    details = PROVIDERS[provider]
    return {
        "id": provider,
        "label": details["label"],
        "model": details["model"],
        "configured": provider_is_configured(provider),
    }


def active_provider(db: Session) -> str:
    row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == PROVIDER_SETTING_KEY))
    value = row.value if row and isinstance(row.value, dict) else {}
    provider = str(value.get("provider") or "gpt").strip().lower()
    return provider if provider in PROVIDERS else "gpt"


def get_provider_settings(db: Session) -> dict:
    selected = active_provider(db)
    return {
        "active_provider": selected,
        "providers": [provider_details(key) for key in ("gpt", "genlook", "pruna")],
    }


def save_active_provider(db: Session, provider: str) -> dict:
    provider = str(provider or "").strip().lower()
    if provider not in PROVIDERS:
        raise ValueError("Choose one of the supported Virtual Try-On providers")
    if not provider_is_configured(provider):
        raise ValueError("The selected provider's API key is not configured in the backend .env file")
    row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == PROVIDER_SETTING_KEY))
    if row is None:
        row = BusinessSetting(key=PROVIDER_SETTING_KEY, value={})
        db.add(row)
    # API keys must never be written to this JSON setting.
    row.value = {"provider": provider}
    db.commit()
    return get_provider_settings(db)


def _provider_upload_tuple(path: Path, max_bytes: int = 9_500_000):
    """Return a requests multipart tuple, reducing oversized images for vendor limits."""
    raw = path.read_bytes()
    if len(raw) <= max_bytes:
        mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        return (path.name, raw, mime)
    try:
        image = Image.open(BytesIO(raw)).convert("RGB")
    except Exception as exc:
        raise RuntimeError("A try-on reference image could not be prepared") from exc
    for max_dimension in (2400, 2000, 1600, 1280):
        resized = image.copy()
        resized.thumbnail((max_dimension, max_dimension))
        for quality in (90, 84, 78, 72):
            buffer = BytesIO()
            resized.save(buffer, format="JPEG", quality=quality, optimize=True)
            data = buffer.getvalue()
            if len(data) <= max_bytes:
                return (f"{path.stem}.jpg", data, "image/jpeg")
    raise RuntimeError("A reference image is too large to send to the selected provider")


def _safe_download(url: str, api_key: str | None, allowed_hosts: set[str], timeout: int) -> bytes:
    parsed = urlparse(str(url or ""))
    if parsed.scheme != "https" or not parsed.hostname or parsed.hostname.lower() not in allowed_hosts:
        raise RuntimeError("The image provider returned an untrusted result URL")
    headers = {"apikey": api_key} if api_key else {}
    response = requests.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()
    if not response.content:
        raise RuntimeError("The image provider returned an empty image")
    return response.content


def _genlook_image(person_path: Path, garment_path: Path, view: str, product, shopper_id: str) -> bytes:
    api_key = settings.GENLOOK_API_KEY.strip()
    base = settings.GENLOOK_API_BASE_URL.rstrip("/")
    timeout = int(settings.GENLOOK_TIMEOUT_SECONDS)
    title = str(getattr(product, "name", "") or "Selected garment").strip()
    description = str(getattr(product, "description", "") or "").strip()
    payload = {
        "products": [{
            "externalId": "retail-" + str(getattr(product, "id", "") or person_path.stem)[:80],
            "title": title[:180],
            "description": (description or f"Retail virtual try-on reference. Requested customer view: {view}.")[:1200],
            "images": [{"source": {"fileKey": "product"}}],
            "validForDays": 1,
        }],
        "person": {"image": {"source": {"fileKey": "person"}}},
        "externalUserId": str(shopper_id)[:100],
        "output": {"watermark": False, "keepForDays": 1},
    }
    response = requests.post(
        f"{base}/try-on",
        headers={"x-api-key": api_key},
        data={"data": json.dumps(payload)},
        files={
            "person": _provider_upload_tuple(person_path),
            "product": _provider_upload_tuple(garment_path),
        },
        timeout=timeout,
    )
    response.raise_for_status()
    body = response.json()
    generation_id = body.get("generationId") or body.get("id")
    if not generation_id:
        raise RuntimeError("The image provider did not return a generation identifier")

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status_response = requests.get(
            f"{base}/generations/{generation_id}",
            headers={"x-api-key": api_key},
            timeout=min(timeout, 30),
        )
        status_response.raise_for_status()
        status = status_response.json()
        state = str(status.get("status") or "").upper()
        if state == "COMPLETED":
            result_url = status.get("resultImageUrl")
            if not result_url:
                raise RuntimeError("The image provider completed without returning an image")
            return _safe_download(
                result_url, None, {"storage.googleapis.com"}, min(timeout, 60)
            )
        if state == "FAILED":
            raise RuntimeError("The image provider could not complete this fitting")
        time.sleep(1)
    raise TimeoutError("The image provider did not complete before the request timeout")


def _pruna_upload(path: Path, api_key: str, base: str, timeout: int) -> str:
    response = requests.post(
        f"{base}/v1/files",
        headers={"apikey": api_key},
        files={"content": _provider_upload_tuple(path)},
        timeout=timeout,
    )
    response.raise_for_status()
    body = response.json()
    url = ((body.get("urls") or {}).get("get"))
    if not url:
        raise RuntimeError("The image provider did not accept the reference image")
    expected_host = urlparse(base).hostname
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != expected_host:
        raise RuntimeError("The image provider returned an untrusted upload URL")
    return url


def _pruna_image(person_path: Path, garment_path: Path, view: str, product) -> bytes:
    api_key = settings.PRUNA_API_KEY.strip()
    base = settings.PRUNA_API_BASE_URL.rstrip("/")
    timeout = int(settings.PRUNA_TIMEOUT_SECONDS)
    person_url = _pruna_upload(person_path, api_key, base, timeout)
    garment_url = _pruna_upload(garment_path, api_key, base, timeout)
    prompt = build_tryon_prompt(
        view,
        product=product,
        is_physical_garment=product is None,
        physical_garment_in_same_image=person_path.resolve() == garment_path.resolve(),
    )
    response = requests.post(
        f"{base}/v1/predictions",
        headers={
            "apikey": api_key,
            "Model": settings.PRUNA_MODEL,
            "Content-Type": "application/json",
        },
        json={"input": {
            "person_image": person_url,
            "garment_images": [garment_url],
            "prompt": prompt,
            "output_format": "png",
            "output_quality": 95,
            "preserve_input_size": True,
        }},
        timeout=timeout,
    )
    response.raise_for_status()
    body = response.json()
    state = str(body.get("status") or "").lower()
    get_url = body.get("get_url")
    if state not in ("succeeded", "failed") and get_url:
        expected_host = urlparse(base).hostname
        parsed = urlparse(get_url)
        if parsed.scheme != "https" or parsed.hostname != expected_host:
            raise RuntimeError("The image provider returned an untrusted status URL")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            poll = requests.get(get_url, headers={"apikey": api_key}, timeout=min(timeout, 30))
            poll.raise_for_status()
            body = poll.json()
            state = str(body.get("status") or "").lower()
            if state in ("succeeded", "failed"):
                break
            time.sleep(1)
    if state != "succeeded":
        raise RuntimeError("The image provider could not complete this fitting")
    result_url = body.get("generation_url")
    if not result_url:
        raise RuntimeError("The image provider completed without returning an image")
    expected_host = urlparse(base).hostname
    return _safe_download(result_url, api_key, {expected_host}, min(timeout, 60))


def generate_tryon_image(
    provider: str,
    person_path: Path,
    garment_path: Path,
    view: str,
    product=None,
    shopper_id: str = "",
) -> bytes:
    """Generate one requested view and return image bytes from the selected provider."""
    if provider not in PROVIDERS:
        raise RuntimeError("Virtual Try-On is not configured")
    if not provider_is_configured(provider):
        raise RuntimeError("Virtual Try-On is temporarily unavailable")
    if provider == "gpt":
        client = OpenAI(
            api_key=settings.OPENAI_API_KEY,
            timeout=settings.OPENAI_TIMEOUT_SECONDS,
            max_retries=settings.OPENAI_MAX_RETRIES,
        )
        single_image = person_path.resolve() == garment_path.resolve()
        with open(person_path, "rb") as person_file:
            if single_image:
                result = client.images.edit(
                    model=settings.OPENAI_IMAGE_MODEL,
                    image=person_file,
                    prompt=build_tryon_prompt(
                        view,
                        is_physical_garment=True,
                        physical_garment_in_same_image=True,
                    ),
                    size="1024x1024",
                    quality="high",
                )
            else:
                with open(garment_path, "rb") as garment_file:
                    result = client.images.edit(
                        model=settings.OPENAI_IMAGE_MODEL,
                        image=[person_file, garment_file],
                        prompt=build_tryon_prompt(
                            view,
                            product=product if product is not None else None,
                            is_physical_garment=product is None,
                        ),
                        size="1024x1024",
                        quality="high",
                    )
        image_data = result.data[0]
        if not image_data.b64_json:
            raise RuntimeError("The image provider returned no generated image")
        import base64
        return base64.b64decode(image_data.b64_json)
    if provider == "genlook":
        return _genlook_image(person_path, garment_path, view, product, shopper_id)
    if provider == "pruna":
        return _pruna_image(person_path, garment_path, view, product)
    raise RuntimeError("Virtual Try-On is not configured")
