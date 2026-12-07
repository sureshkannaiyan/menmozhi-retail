import unittest
from datetime import datetime, timedelta, timezone

from app.services.device_analytics import classify_device_type, session_duration_seconds


class DeviceAnalyticsTests(unittest.TestCase):
    def test_classifies_mobile(self):
        self.assertEqual(classify_device_type("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile"), "mobile")

    def test_classifies_tablet(self):
        self.assertEqual(classify_device_type("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)"), "tablet")

    def test_classifies_smart_tv(self):
        self.assertEqual(classify_device_type("Mozilla/5.0 (SMART-TV; Linux; Tizen 7.0)"), "smart_tv")

    def test_kiosk_mode_overrides_browser_device(self):
        self.assertEqual(classify_device_type("Mozilla/5.0 (Windows NT 10.0; Win64; x64)", device_mode="kiosk"), "kiosk")

    def test_defaults_to_desktop(self):
        self.assertEqual(classify_device_type("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), "desktop")

    def test_duration_uses_explicit_end(self):
        start=datetime(2026,12,7,10,0,tzinfo=timezone.utc)
        end=start+timedelta(minutes=12,seconds=4)
        self.assertEqual(session_duration_seconds(start,start+timedelta(minutes=3),end),724)

    def test_duration_uses_now_for_active_session(self):
        start=datetime(2026,12,7,10,0,tzinfo=timezone.utc)
        now=start+timedelta(minutes=5)
        self.assertEqual(session_duration_seconds(start,start,now=now,active=True),300)


if __name__ == "__main__":
    unittest.main()
