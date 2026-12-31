"""Muse gadget commands. All returned times use the Dot owner's local zone."""
import fcntl
import http.client
import ipaddress
import json
import os
import sys
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_TIMEZONE = "America/New_York"
ZONE = ZoneInfo(DEFAULT_TIMEZONE)
UTC = timezone.utc
CONFIG = Path("/etc/muse-dot-controls.conf")


def configured_zone(config_path=None, env=None):
    """Resolve IANA timezone from env, optional 3rd line of CONFIG, or default."""
    environ = os.environ if env is None else env
    name = (environ.get("MUSE_DOT_TIMEZONE") or "").strip()
    if not name:
        path = CONFIG if config_path is None else Path(config_path)
        if path.is_file():
            parts = path.read_text().split()
            if len(parts) >= 3:
                name = parts[2]
    if not name:
        name = DEFAULT_TIMEZONE
    return ZoneInfo(name)


def require(valid, message):
    if not valid:
        raise ValueError(message)


def alarm_time(day, clock, now, zone=None):
    tz = ZONE if zone is None else zone
    local = now.astimezone(tz)
    hour = time.fromisoformat(clock)
    require(hour.strftime("%H:%M") == clock, "Use HH:MM in 24-hour time")
    if day in ("today", "tomorrow", "next"):
        target = local.date() + timedelta(days=int(day == "tomorrow"))
        if day == "next" and hour <= local.time():
            target += timedelta(days=1)
    else:
        target = date.fromisoformat(day)
    wall = datetime.combine(target, hour)
    choices = set()
    for fold in (0, 1):
        stamp = wall.replace(tzinfo=tz, fold=fold).astimezone(UTC)
        if stamp.astimezone(tz).replace(tzinfo=None) == wall:
            choices.add(stamp)
    require(len(choices) == 1, "Clock change makes this time missing or ambiguous. Ask for another time.")
    result = choices.pop()
    require(result > now, "Time already passed. Confirm the intended date.")
    return result


def request(path, payload=None):
    parts = CONFIG.read_text().split()
    require(len(parts) >= 2, "Invalid controls configuration")
    host, key = parts[0], parts[1]
    require(host == "127.0.0.1" or ipaddress.ip_address(host) in ipaddress.ip_network("100.64.0.0/10"), "Invalid Dot address")
    conn = http.client.HTTPConnection(host, 8765, timeout=5)
    try:
        body = None if payload is None else json.dumps(payload).encode()
        conn.request("GET" if body is None else "POST", "/v1/" + path, body,
                     {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        res = conn.getresponse()
        require(res.status == 200, "Dot rejected or could not verify request. Check status before retry.")
        obj = json.loads(res.read(2 << 20))
        require(obj["device_id"] == "rootdot" and obj["version"] == 1, "Unexpected device")
        if payload:
            require(obj["command_id"] == payload["command_id"], "Mismatched receipt")
            require(obj["status"] == "accepted", obj.get("error", {}).get("code", "Rejected"))
        return obj
    finally:
        conn.close()


def summary(item, now):
    due = datetime.fromisoformat(item["due_at"])
    out = {k: item[k] for k in ("kind", "label", "id", "state", "revision")}
    out["local_due"] = due.astimezone(ZONE).isoformat(timespec="seconds")
    if item["state"] == "scheduled":
        out["seconds_left"] = max(0, round((due - now).total_seconds()))
    return out


def run(action, args):
    cmd = dict(version=1, device_id="rootdot", command_id="muse-" + uuid.uuid4().hex)
    if action == "volume":
        level = args["percent"]
        require(type(level) is int and 0 <= level <= 100, "Expected 0 to 100 percent")
        return {"applied_percent": request("volume", dict(cmd, percent=level))["percent"]}
    snapshot = request("snapshot")
    now = datetime.now(UTC)
    active = [summary(x, now) for x in snapshot["resources"] or []
              if x["state"] in ("scheduled", "paused", "ringing", "snoozed")]
    if action == "list":
        health = request("health")
        return dict(local_now=now.astimezone(ZONE).isoformat(timespec="seconds"),
                    clock_valid=health["clock_valid"], alarm_ringing=health["alarm_ringing"],
                    timer_ringing=health["timer_ringing"], active=active)
    require(snapshot["clock_valid"], "Dot clock is not synced")
    if action == "cancel":
        item = next((x for x in active if x["id"] == args["id"]), None)
        require(item and item["revision"] == args["revision"], "Get a fresh list first")
        require(item["state"] in ("scheduled", "paused"), "Use physical controls for a ringing alarm")
        op = item["kind"] + ".cancel"
        payload = dict(resource_id=item["id"], expected_revision=item["revision"])
    else:
        label = args.get("label", "").strip()
        require(len(label) <= 80 and (not label or label.isprintable()), "Use a short label")
        if action == "alarm":
            at = alarm_time(args["day"], args["time"], now)
            op, payload = "alarm.create", dict(at=at.isoformat(), label=label)
            duplicate = next((x for x in active if x["kind"] == "alarm" and
                              datetime.fromisoformat(x["local_due"]) == at), None)
        elif action == "timer":
            seconds = args["seconds"]
            require(type(seconds) is int and 1 <= seconds <= 86400, "Expected 1 to 86400 seconds")
            op, payload = "timer.start", dict(seconds=seconds, label=label)
            duplicate = next((x for x in active if x["kind"] == "timer" and
                              x["label"] == label and abs(x.get("seconds_left", -100) - seconds) <= 5), None)
        else:
            raise ValueError("Unknown command")
        if duplicate:
            return dict(status="already_scheduled", resource=duplicate)
    cmd.update(operation=op, payload=payload, expires_at=(now + timedelta(seconds=25)).isoformat())
    result = request("execute", cmd)
    return dict(status="accepted", resource=summary(result["resource"], now))


if __name__ == "__main__":
    try:
        ZONE = configured_zone()
        with CONFIG.open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            print(json.dumps(run(sys.argv[1], json.load(sys.stdin))))
    except ValueError as error:
        sys.exit(str(error))
    except Exception:
        sys.exit("Dot command unconfirmed. Check dot.list before retrying.")
