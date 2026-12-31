"""Generate fresh-install files locally in a private staging directory."""
import json
import secrets
import sys
from pathlib import Path


def configure(state, key):
    state.setdefault("brain", {}).update(mode="hermes", llm="http://127.0.0.1:8792", key=key)
    wake = state.setdefault("wake", {})
    slot = dict((wake.get("words") or [{}])[0])
    slot.update(id="hey_muse", buffer=650, delivery="whole", follow_up=0,
                max_listen=15, max_think=90, playing_threshold=.75,
                recordings=0, threshold=.60, tone="home_assistant", effect="Pulse")
    wake["words"] = [slot]
    return state


if __name__ == "__main__":
    output = Path(sys.argv[1])
    state = json.load(sys.stdin)
    key = secrets.token_hex(32)
    output.mkdir(mode=0o700)
    files = {
        "state.json": json.dumps(configure(state, key), separators=(",", ":")),
        "device.json": json.dumps(dict(device_id="rootdot", bind="127.0.0.1:8765",
                                       token_file="/data/rootdot/device.token")),
        "device.token": secrets.token_hex(32) + "\n",
        "voice.key": key + "\n",
    }
    for name, data in files.items():
        path = output / name
        path.touch(mode=0o600, exist_ok=False)
        path.write_text(data)
