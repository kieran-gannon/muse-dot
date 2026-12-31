"""Generate Muse gadget command schemas for the configured local timezone."""
import argparse
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_COMMANDS = Path(__file__).parent / "commands"
LABEL = {"label": ("string", "Optional short spoken name.")}


def write_commands(output_dir=DEFAULT_COMMANDS, tz_name=DEFAULT_TIMEZONE):
    ZoneInfo(tz_name)  # validate IANA timezone name
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    def define(action, description, required=None, optional=None):
        spec = dict(description=description, timeout_ms=18000,
                    exec=["/usr/bin/python3", "-I", "/usr/local/lib/muse-dot/dot.py", action])
        for field, params in (("required", required), ("optional", optional)):
            if params:
                spec[field] = {k: dict(type=t, description=d) for k, (t, d) in params.items()}
        (out / ("dot." + action + ".json")).write_text(json.dumps(spec, indent=2) + "\n")

    define("alarm", "Set a one-time local wake-up alarm on the Muse Echo Dot. Use for wake me up or set an alarm. Confirm only the returned local date and time.", {
        "day": ("string", f"today, tomorrow, next (next occurrence if unspecified), or YYYY-MM-DD in {tz_name}."),
        "time": ("string", "Local 24-hour HH:MM. Ask if AM/PM is unclear.")}, LABEL)
    define("timer", "Start a local audible countdown timer on the Muse Echo Dot when asked. Confirm only after success.", {
        "seconds": ("integer", "Duration in seconds, 1 to 86400.")}, LABEL)
    define("list", f"Read current {tz_name} local time, active managed Echo Dot alarms and timers, remaining seconds, and ringing status. Use before cancellation.")
    define("cancel", "Cancel one pending Echo Dot timer or alarm explicitly requested by the user. First use dot.list. Ask which one if ambiguous. Cannot silence ringing.", {
        "id": ("string", "Exact id from dot.list."), "revision": ("integer", "Exact revision from dot.list.")})
    define("volume", "Set the Muse Echo Dot speaker volume on explicit request. Report the applied percentage. Does not change alarm volume.", {
        "percent": ("integer", "Absolute speaker volume from 0 to 100.")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timezone", default=os.environ.get("MUSE_DOT_TIMEZONE") or DEFAULT_TIMEZONE,
                        help="IANA timezone name (default: %(default)s)")
    parser.add_argument("--output", default=str(DEFAULT_COMMANDS),
                        help="Output directory for command JSON files")
    args = parser.parse_args()
    write_commands(args.output, args.timezone)
