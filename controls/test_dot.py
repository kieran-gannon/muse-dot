import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import define
import dot


class Controls(unittest.TestCase):
    def test_local_day_at_midnight_utc(self):
        now = datetime.fromisoformat("2026-12-31T01:30:00+00:00")
        self.assertEqual(dot.alarm_time("tomorrow", "07:15", now).isoformat(),
                         "2026-12-31T12:15:00+00:00")
        self.assertEqual(dot.alarm_time("next", "21:00", now).isoformat(),
                         "2026-12-31T02:00:00+00:00")
        with self.assertRaises(ValueError):
            dot.alarm_time("today", "07:15", now)

    def test_clock_changes(self):
        now = datetime.fromisoformat("2026-01-01T12:00:00+00:00")
        for day, clock in (("2026-03-08","02:15"), ("2026-11-01","01:30")):
            with self.assertRaises(ValueError):
                dot.alarm_time(day, clock, now)

    @patch("dot.request")
    def test_timer_limits(self, request):
        request.return_value = {"clock_valid": True, "resources": []}
        for seconds in [True, 0, 86401, 1.5]:
            with self.assertRaises(ValueError):
                dot.run("timer", {"seconds": seconds})
        self.assertTrue(all(c.args == ("snapshot",) for c in request.call_args_list))

    @patch("dot.request")
    def test_cancel_missing(self, request):
        request.return_value = {"clock_valid": True, "resources": []}
        with self.assertRaises(ValueError):
            dot.run("cancel", {"id": "old", "revision": 1})
        request.assert_called_once_with("snapshot")

    @patch("dot.request")
    def test_volume_limits(self, request):
        for value in [-5, 101, False]:
            with self.assertRaises(ValueError):
                dot.run("volume", {"percent": value})
        request.assert_not_called()

    def test_configurable_timezone(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "controls.conf"
            cfg.write_text("127.0.0.1\n" + "a" * 64 + "\n")
            self.assertEqual(dot.configured_zone(cfg, env={}), ZoneInfo("America/New_York"))
            self.assertEqual(dot.configured_zone(cfg, env={"MUSE_DOT_TIMEZONE": "Europe/London"}),
                             ZoneInfo("Europe/London"))
            cfg.write_text("127.0.0.1\n" + "a" * 64 + "\nAmerica/Los_Angeles\n")
            self.assertEqual(dot.configured_zone(cfg, env={}), ZoneInfo("America/Los_Angeles"))
            # Env var takes precedence over config file line 3
            self.assertEqual(dot.configured_zone(cfg, env={"MUSE_DOT_TIMEZONE": "UTC"}),
                             ZoneInfo("UTC"))
            now = datetime.fromisoformat("2026-12-31T01:30:00+00:00")
            self.assertEqual(
                dot.alarm_time("tomorrow", "07:15", now, zone=ZoneInfo("America/Los_Angeles")).isoformat(),
                "2026-12-31T15:15:00+00:00",
            )
            with self.assertRaises(ZoneInfoNotFoundError):
                dot.configured_zone(cfg, env={"MUSE_DOT_TIMEZONE": "Not/AZone"})

    def test_define_timezone_schemas(self):
        with tempfile.TemporaryDirectory() as tmp:
            define.write_commands(tmp, tz_name="Europe/London")
            alarm = json.loads((Path(tmp) / "dot.alarm.json").read_text())
            listing = json.loads((Path(tmp) / "dot.list.json").read_text())
            self.assertIn("Europe/London", alarm["required"]["day"]["description"])
            self.assertIn("Europe/London", listing["description"])
            with self.assertRaises(ZoneInfoNotFoundError):
                define.write_commands(tmp, tz_name="Invalid/Zone")
