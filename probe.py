"""Inspect an idle TECHO5 USB console on Linux."""
import argparse
import os
import select
import subprocess
import termios
import time
import tty

COMMAND = """echo BEGIN_PROBE
uname -m
grep -q capture /proc/asound/pcm && echo capture-present
grep -q playback /proc/asound/pcm && echo playback-present
pidof echod >/dev/null && echo echod-running
grep -q 1 /sys/class/net/wlan0/carrier && echo wifi-carrier
echo END_PROBE"""
KNOWN = {"armv7l", "capture-present", "playback-present", "echod-running", "wifi-carrier"}


def probe(port):
    props = subprocess.check_output(
        ["udevadm", "info", "-q", "property", "-n", port], text=True
    ).splitlines()
    if not {"ID_VENDOR=TECHO5", "ID_MODEL=Echo"}.issubset(props):
        raise SystemExit("Expected a TECHO5 Echo USB console.")
    with open(port, "r+b", buffering=0) as console:
        fd = console.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            console.write((COMMAND.replace("\n", "; ") + "\r").encode())
            deadline = time.monotonic() + 5
            data = b""
            while time.monotonic() < deadline:
                if not select.select([fd], [], [], 0.2)[0]:
                    continue
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                data += chunk
                lines = data.decode(errors="replace").splitlines()
                if "BEGIN_PROBE" in lines and "END_PROBE" in lines:
                    return lines[lines.index("BEGIN_PROBE") + 1:lines.index("END_PROBE")]
            raise SystemExit("No complete reply. Check the serial console prompt.")
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, saved)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port")
    for line in probe(parser.parse_args().port):
        if line in KNOWN:
            print(line)
