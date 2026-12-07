"""Device classification helpers for login/session analytics."""

DEVICE_TYPES = ("desktop", "mobile", "tablet", "smart_tv", "kiosk")


def classify_device_type(user_agent: str | None, device_hint: str | None = None,
                         device_mode: str | None = None) -> str:
    """Classify a browser/device without relying on IP geolocation."""
    mode = (device_mode or "").strip().lower()
    if mode == "kiosk":
        return "kiosk"

    ua = (user_agent or "").lower()
    hint = (device_hint or "").strip().lower().replace("-", "_").replace(" ", "_")

    if any(token in ua for token in ("smart-tv", "smarttv", "hbbtv", "googletv", "appletv", "tizen", "webos", "netcast")):
        return "smart_tv"
    if any(token in ua for token in ("ipad", "tablet", "kindle", "silk")) or ("android" in ua and "mobile" not in ua):
        return "tablet"
    if any(token in ua for token in ("iphone", "ipod", "android", "mobile", "windows phone", "blackberry")):
        return "mobile"
    if hint in DEVICE_TYPES:
        return hint
    return "desktop"


def session_duration_seconds(created_at, last_seen_at, ended_at=None, now=None,
                             active: bool = False) -> int:
    """Calculate duration using explicit logout, live now, or last heartbeat."""
    from datetime import datetime, timezone
    start = created_at
    end = ended_at
    if active:
        end = now or datetime.now(timezone.utc)
    if end is None:
        end = last_seen_at or start
    if start is None or end is None:
        return 0
    if end.tzinfo is None and getattr(start, "tzinfo", None) is not None:
        end = end.replace(tzinfo=start.tzinfo)
    if start.tzinfo is None and getattr(end, "tzinfo", None) is not None:
        start = start.replace(tzinfo=end.tzinfo)
    return max(0, int((end - start).total_seconds()))
