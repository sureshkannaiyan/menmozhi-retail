"""Server-side adapters for the platform-wide Virtual Try-On provider.

The active provider and encrypted provider API keys are stored in business_settings.
The encryption key remains outside the database in the backend environment.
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
from cryptography.fernet import Fernet, InvalidToken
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
    "gemini_nano_banana_3": {"label": "Google Gemini Nano Banana 3", "model": "gemini-nano-banana-3"},
}
PROVIDER_SETTING_KEY = "tryon_provider"
PROVIDER_CREDENTIALS_SETTING_KEY = "tryon_provider_credentials"


def _fernet() -> Fernet:
    key = str(settings.AI_CREDENTIALS_ENCRYPTION_KEY or "").strip()
    if not key:
        raise ValueError(
            "Server-side AI credential encryption is not configured. "
            "Set AI_CREDENTIALS_ENCRYPTION_KEY in backend/.env first."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError, TypeError) as exc:
        raise ValueError("AI_CREDENTIALS_ENCRYPTION_KEY is invalid") from exc


def _encrypt_api_key(api_key: str) -> str:
    return _fernet().encrypt(api_key.encode("utf-8")).decode("ascii")


def _decrypt_api_key(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError, ValueError) as exc:
        raise RuntimeError(
            "Saved Virtual Try-On credentials cannot be decrypted. "
            "Check AI_CREDENTIALS_ENCRYPTION_KEY."
        ) from exc


def _environment_api_key(provider: str) -> str:
    values = {
        "gpt": settings.OPENAI_API_KEY,
        "genlook": settings.GENLOOK_API_KEY,
        "pruna": settings.PRUNA_API_KEY,
        "gemini_nano_banana_3": settings.GEMINI_NANO_BANANA_3_CREDENTIALS_JSON,
    }
    return str(values.get(provider) or "").strip()


def _gemini_service_account_info(value: str) -> dict:
    """Validate the JSON key required by Gemini Enterprise/Vertex AI; never expose it."""
    try:
        info = json.loads(str(value or ""))
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Paste a valid Google Cloud service-account JSON key") from exc
    if not isinstance(info, dict) or info.get("type") != "service_account":
        raise ValueError("Nano Banana 3 requires a Google Cloud service-account JSON key, not a Gemini API key")
    if not all(str(info.get(key) or "").strip() for key in ("project_id", "client_email", "private_key")):
        raise ValueError("The service-account JSON must include project_id, client_email and private_key")
    return info


def _gemini_project_id(db: Session | None = None) -> str:
    credential_json = get_provider_api_key("gemini_nano_banana_3", db)
    if not credential_json:
        return str(settings.GEMINI_NANO_BANANA_3_PROJECT_ID or "").strip()
    info = _gemini_service_account_info(credential_json)
    return str(settings.GEMINI_NANO_BANANA_3_PROJECT_ID or info.get("project_id") or "").strip()


def _saved_api_key_token(db: Session, provider: str) -> str:
    row = db.scalar(
        select(BusinessSetting).where(
            BusinessSetting.key == PROVIDER_CREDENTIALS_SETTING_KEY
        )
    )
    value = row.value if row and isinstance(row.value, dict) else {}
    return str(value.get(provider) or "").strip()


def get_provider_api_key(provider: str, db: Session | None = None) -> str:
    if provider not in PROVIDERS:
        return ""
    if db is not None:
        token = _saved_api_key_token(db, provider)
        if token:
            return _decrypt_api_key(token)
    return _environment_api_key(provider)


def provider_credentials_source(provider: str, db: Session | None = None) -> str:
    if db is not None:
        token = _saved_api_key_token(db, provider)
        if token:
            try:
                saved_value = _decrypt_api_key(token)
                if provider == "gemini_nano_banana_3":
                    _gemini_service_account_info(saved_value)
                return "dashboard"
            except (RuntimeError, ValueError):
                return "dashboard_unavailable"
    environment_value = _environment_api_key(provider)
    if environment_value:
        try:
            if provider == "gemini_nano_banana_3":
                _gemini_service_account_info(environment_value)
            return "environment"
        except ValueError:
            return "environment_unavailable"
    return "missing"


def provider_is_configured(provider: str, db: Session | None = None) -> bool:
    try:
        credential = get_provider_api_key(provider, db)
        if not credential:
            return False
        if provider == "gemini_nano_banana_3":
            info = _gemini_service_account_info(credential)
            return bool(str(settings.GEMINI_NANO_BANANA_3_PROJECT_ID or info.get("project_id") or "").strip())
        return True
    except (RuntimeError, ValueError):
        return False


def provider_details(provider: str, db: Session | None = None) -> dict:
    details = PROVIDERS[provider]
    result = {
        "id": provider,
        "label": details["label"],
        "model": details["model"],
        "configured": provider_is_configured(provider, db),
        "credential_source": provider_credentials_source(provider, db),
    }
    if provider == "gemini_nano_banana_3":
        result["project_id"] = _gemini_project_id(db) if result["configured"] else ""
        result["credential_type"] = "google_cloud_service_account"
    return result


def active_provider(db: Session) -> str:
    row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == PROVIDER_SETTING_KEY))
    value = row.value if row and isinstance(row.value, dict) else {}
    provider = str(value.get("provider") or "gpt").strip().lower()
    return provider if provider in PROVIDERS else "gpt"


def get_provider_settings(db: Session) -> dict:
    selected = active_provider(db)
    try:
        _fernet()
        encryption_configured = True
    except ValueError:
        encryption_configured = False
    return {
        "active_provider": selected,
        "encryption_configured": encryption_configured,
        "providers": [
            provider_details(key, db) for key in ("gpt", "genlook", "pruna", "gemini_nano_banana_3")
        ],
    }


def save_provider_api_key(db: Session, provider: str, api_key: str) -> dict:
    provider = str(provider or "").strip().lower()
    if provider not in PROVIDERS:
        raise ValueError("Choose a supported Virtual Try-On provider")
    secret = str(api_key or "").strip()
    if len(secret) < 10 or len(secret) > 16000:
        raise ValueError("Enter a valid credential (10 to 16000 characters)")
    if provider == "gemini_nano_banana_3":
        info = _gemini_service_account_info(secret)
        if not str(settings.GEMINI_NANO_BANANA_3_PROJECT_ID or info.get("project_id") or "").strip():
            raise ValueError("The Google Cloud project ID is missing from the service-account JSON")
    encrypted = _encrypt_api_key(secret)
    row = db.scalar(
        select(BusinessSetting).where(
            BusinessSetting.key == PROVIDER_CREDENTIALS_SETTING_KEY
        )
    )
    if row is None:
        row = BusinessSetting(key=PROVIDER_CREDENTIALS_SETTING_KEY, value={})
        db.add(row)
    value = row.value if isinstance(row.value, dict) else {}
    row.value = {**value, provider: encrypted}
    db.commit()
    return get_provider_settings(db)


def delete_provider_api_key(db: Session, provider: str) -> dict:
    provider = str(provider or "").strip().lower()
    if provider not in PROVIDERS:
        raise ValueError("Choose a supported Virtual Try-On provider")
    row = db.scalar(
        select(BusinessSetting).where(
            BusinessSetting.key == PROVIDER_CREDENTIALS_SETTING_KEY
        )
    )
    if (
        active_provider(db) == provider
        and not _environment_api_key(provider)
        and row is not None
        and isinstance(row.value, dict)
        and provider in row.value
    ):
        raise ValueError("Select another configured provider before removing the active provider key")
    if row is not None and isinstance(row.value, dict) and provider in row.value:
        value = dict(row.value)
        value.pop(provider, None)
        row.value = value
        db.commit()
    return get_provider_settings(db)


def save_active_provider(db: Session, provider: str) -> dict:
    provider = str(provider or "").strip().lower()
    if provider not in PROVIDERS:
        raise ValueError("Choose one of the supported Virtual Try-On providers")
    if not provider_is_configured(provider, db):
        raise ValueError("Configure this provider's API key before activating it")
    row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == PROVIDER_SETTING_KEY))
    if row is None:
        row = BusinessSetting(key=PROVIDER_SETTING_KEY, value={})
        db.add(row)
    row.value = {"provider": provider}
    db.commit()
    return get_provider_settings(db)


def _gemini_nano_banana_3_image(person_path: Path, garment_path: Path, view: str, product=None, db: Session | None = None, body_measurements: dict | None = None) -> bytes:
    """Run Nano Banana 3 image editing through the Google Cloud global Gemini endpoint."""
    credential_json = get_provider_api_key("gemini_nano_banana_3", db)
    if not credential_json:
        raise RuntimeError("Google Gemini Nano Banana 3 credentials are not configured")
    info = _gemini_service_account_info(credential_json)
    project_id = str(settings.GEMINI_NANO_BANANA_3_PROJECT_ID or info.get("project_id") or "").strip()
    if not project_id:
        raise RuntimeError("The Google Cloud project ID is not configured for Nano Banana 3")

    try:
        from google import genai
        from google.genai import types
        from google.oauth2 import service_account
    except ImportError as exc:
        raise RuntimeError("The Google Gen AI SDK is missing. Install the backend google-genai dependency.") from exc

    credentials = service_account.Credentials.from_service_account_info(
        info,
        scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    client = genai.Client(
        enterprise=True,
        project=project_id,
        location="global",
        credentials=credentials,
        http_options=types.HttpOptions(api_version="v1"),
    )
    try:
        single_image = person_path.resolve() == garment_path.resolve()
        prompt = build_tryon_prompt(
            view,
            product=product,
            is_physical_garment=product is None,
            physical_garment_in_same_image=single_image,
            body_measurements=body_measurements,
        )
        person_name, person_bytes, person_mime = _provider_upload_tuple(person_path)
        content_parts = [types.Part.from_text(text=prompt)]
        content_parts.append(types.Part.from_bytes(data=person_bytes, mime_type=person_mime))
        if not single_image:
            garment_name, garment_bytes, garment_mime = _provider_upload_tuple(garment_path)
            content_parts.append(types.Part.from_bytes(data=garment_bytes, mime_type=garment_mime))
        response = client.models.generate_content(
            model="gemini-nano-banana-3",
            contents=content_parts,
            config=types.GenerateContentConfig(
                response_modalities=["TEXT", "IMAGE"],
                thinking_config=types.ThinkingConfig(
                    thinking_level="MEDIUM",
                    include_thoughts=False,
                ),
                image_config=types.ImageConfig(
                    aspect_ratio="1:1",
                    image_size="1K",
                ),
            ),
        )
        for candidate in response.candidates or []:
            for part in (candidate.content.parts if candidate.content else []) or []:
                if part.inline_data and part.inline_data.data:
                    return bytes(part.inline_data.data)
        raise RuntimeError("Google Gemini Nano Banana 3 returned no inline image output")
    finally:
        client.close()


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


def _genlook_image(person_path: Path, garment_path: Path, view: str, product, shopper_id: str, api_key: str, body_measurements: dict | None = None) -> bytes:
    base = settings.GENLOOK_API_BASE_URL.rstrip("/")
    timeout = int(settings.GENLOOK_TIMEOUT_SECONDS)
    title = str(getattr(product, "name", "") or "Selected garment").strip()
    description = str(getattr(product, "description", "") or "").strip()
    fit_guidance = build_tryon_prompt(view, product=product, is_physical_garment=product is None, body_measurements=body_measurements)
    description = (description + "\n\nVirtual fitting guidance: " + fit_guidance).strip()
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


def _pruna_image(person_path: Path, garment_path: Path, view: str, product, api_key: str, body_measurements: dict | None = None) -> bytes:
    base = settings.PRUNA_API_BASE_URL.rstrip("/")
    timeout = int(settings.PRUNA_TIMEOUT_SECONDS)
    person_url = _pruna_upload(person_path, api_key, base, timeout)
    garment_url = _pruna_upload(garment_path, api_key, base, timeout)
    prompt = build_tryon_prompt(
        view,
        product=product,
        is_physical_garment=product is None,
        physical_garment_in_same_image=person_path.resolve() == garment_path.resolve(),
        body_measurements=body_measurements,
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
    db: Session | None = None,
    body_measurements: dict | None = None,
) -> bytes:
    """Generate one requested view and return image bytes from the selected provider."""
    if provider not in PROVIDERS:
        raise RuntimeError("Virtual Try-On is not configured")
    api_key = get_provider_api_key(provider, db)
    if not api_key:
        raise RuntimeError("Virtual Try-On is temporarily unavailable")
    if provider == "gpt":
        client = OpenAI(
            api_key=api_key,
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
                        body_measurements=body_measurements,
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
                            body_measurements=body_measurements,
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
        return _genlook_image(person_path, garment_path, view, product, shopper_id, api_key, body_measurements=body_measurements)
    if provider == "pruna":
        return _pruna_image(person_path, garment_path, view, product, api_key, body_measurements=body_measurements)
    if provider == "gemini_nano_banana_3":
        return _gemini_nano_banana_3_image(person_path, garment_path, view, product, db, body_measurements=body_measurements)
    raise RuntimeError("Virtual Try-On is not configured")
