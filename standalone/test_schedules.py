"""Stock TECHO5 config.Alarm, Snooze and LocalTimer wire formats."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from check_schedules import check


class StockScheduleTests(unittest.TestCase):
    zone = ZoneInfo("America/New_York")
    # Saturday just before midnight in the stock clock's zone.
    now = datetime.fromisoformat("2027-01-02T23:59:10-05:00").timestamp()
    due = "2027-01-03T05:00:00Z"

    def test_local_timer_and_snooze(self):
        for state in (
            {"timers": {"local": [{"total": 60000000000, "finish": self.due}]}},
            {"alarms": {"snoozed": [{"key": "a", "at": self.due}]}},
            {"alarms": {"held": {"key": "a", "at": self.due}}},
        ):
            with self.subTest(state=state), self.assertRaisesRegex(SystemExit, "due within"):
                check(state, self.zone, self.now)

    def test_paused_timer_and_inactive_alarms(self):
        check({"timers": {"local": [{"finish": "0001-01-01T00:00:00Z", "left": 1000}]},
               "alarms": {"list": [
                   {"on": False, "hour": 0, "minute": 0},
                   {"on": True, "hour": 0, "minute": 0, "days": 2},
                   {"on": True, "hour": 0, "minute": 0, "date": "2027-01-04"},
               ]}}, self.zone, self.now)

    def test_sunday_mask_and_one_offs(self):
        for options in ({}, {"days": 1}, {"date": "2027-01-03"}):
            alarm = dict(on=True, hour=0, minute=0, **options)
            with self.subTest(options=options), self.assertRaisesRegex(SystemExit, "alarm is due"):
                check({"alarms": {"list": [alarm]}}, self.zone, self.now)

    def test_clock_change(self):
        alarm = {"on": True, "hour": 1, "minute": 30}
        for offset in ("-04:00", "-05:00"):
            now = datetime.fromisoformat("2027-11-07T01:29:00" + offset)
            with self.subTest(offset=offset), self.assertRaisesRegex(SystemExit, "alarm is due"):
                check({"alarms": {"list": [alarm]}}, self.zone, now.timestamp())

    def test_timer_boundary(self):
        for seconds in (-60, 120):
            due = datetime.fromtimestamp(self.now + seconds, self.zone)
            with self.subTest(seconds=seconds), self.assertRaisesRegex(SystemExit, "timer is due"):
                check({"timers": {"local": [{"finish": due.isoformat()}]}}, self.zone, self.now)
