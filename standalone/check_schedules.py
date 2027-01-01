"""Read a TECHO5 stock state snapshot on stdin before fresh installation."""
import json
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def check(state, zone, now):
    def imminent(kind):
        raise SystemExit(f"ERROR: {kind} is due within 2 minutes; wait or pass --force-schedules")

    def timestamp(value, kind):
        if not value:
            return
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.year == 1:  # Go zero time (paused timer)
            return
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if -60 <= dt.timestamp() - now <= 120:
            imminent(kind)

    # Scan actual instants, including both folds at a daylight-saving change.
    minutes = [datetime.fromtimestamp(m * 60, zone)
               for m in range(int((now - 60) // 60), int((now + 120) // 60) + 1)
               if m * 60 >= now - 60]
    alarms = state.get("alarms") or {}
    if isinstance(alarms, dict):
        for snooze in alarms.get("snoozed") or []:
            timestamp(snooze.get("at"), "snoozed alarm")
        if alarms.get("held"):
            timestamp(alarms["held"].get("at"), "held alarm")

    for kind in ("alarm", "timer"):
        group = state.get(kind + "s") or []
        if isinstance(group, dict):
            items = [item for key in ("local", "list", "items") for item in group.get(key) or []]
        else:
            items = group
        for item in items:
            if item.get("on") is False or item.get("enabled") is False:
                continue
            if item.get("ringing") or item.get("state") in ("ringing", "snoozed"):
                raise SystemExit(f"ERROR: active {kind} is ringing or snoozed")
            for key in ("finish", "due_at", "next_fire", "fire_at", "ends_at"):
                timestamp(item.get(key), kind)
            rem = item.get("remaining_seconds")
            if rem is not None and 0 <= rem <= 120 and item.get("state") in ("running", "scheduled"):
                imminent(kind)
            if kind == "alarm" and item.get("on"):
                days = item.get("days", 0)
                for dt in minutes:
                    if (dt.hour, dt.minute) != (item["hour"], item["minute"]):
                        continue
                    # TECHO5 numbers Sunday as bit zero. A zero mask is a one-off.
                    if days:
                        if not days & (1 << (dt.isoweekday() % 7)):
                            continue
                    elif item.get("date") and item["date"] != dt.date().isoformat():
                        continue
                    imminent(kind)


if __name__ == "__main__":
    try:
        check(json.load(sys.stdin), ZoneInfo(sys.argv[1]), time.time())
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError):
        raise SystemExit("ERROR: cannot read stock schedules; check state.json and timezone") from None
    print("stock schedule check OK (no imminent alarms/timers found)")
