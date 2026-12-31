import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class FirstInstall(unittest.TestCase):
    def test_staging(self):
        original = {"alarms": [{"id": 12}], "wifi": {"name": "example"},
                    "wake": {"stop": True, "words": [{"id": "old"}]}}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "config"
            command = [sys.executable, Path(__file__).with_name("configure.py"), out]
            subprocess.run(command, input=json.dumps(original), text=True, check=True)
            state = json.loads((out / "state.json").read_text())
            for field in ("alarms", "wifi"):
                self.assertEqual(state[field], original[field])
            self.assertTrue(state["wake"]["stop"])
            self.assertEqual(state["wake"]["words"][0]["id"], "hey_muse")
            key = (out / "voice.key").read_text().strip()
            self.assertEqual(state["brain"]["key"], key)
            self.assertNotEqual(key, (out / "device.token").read_text().strip())
            self.assertEqual(json.loads((out / "device.json").read_text())["bind"],
                             "127.0.0.1:8765")
            for file in out.iterdir():
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            self.assertNotEqual(subprocess.run(command, input="{}", text=True,
                                               capture_output=True).returncode, 0)
