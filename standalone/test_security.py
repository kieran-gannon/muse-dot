"""Regression tests for v0.1.1 security and reliability hardening."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import dot_runtime

REPO = Path(__file__).resolve().parents[1]


class BoundedLogTests(unittest.TestCase):
    def test_writes_under_cap_pass_through(self):
        with tempfile.TemporaryFile() as tmp:
            writer = dot_runtime.BoundedLogWriter(tmp.fileno(), max_bytes=1024, tail_bytes=256)
            writer.write("hello\n")
            writer.write("world\n")
            tmp.seek(0)
            self.assertEqual(tmp.read(), b"hello\nworld\n")
            self.assertEqual(writer.truncations, 0)

    def test_truncates_in_place_and_keeps_tail(self):
        with tempfile.TemporaryFile() as tmp:
            writer = dot_runtime.BoundedLogWriter(tmp.fileno(), max_bytes=512, tail_bytes=128)
            for i in range(40):
                writer.write(f"line-{i:02d}-" + ("x" * 20) + "\n")
            size = os.fstat(tmp.fileno()).st_size
            self.assertLessEqual(size, 512)
            self.assertGreater(writer.truncations, 0)
            tmp.seek(0)
            content = tmp.read()
            self.assertTrue(content.startswith(b"[muse-log] truncated at "))
            self.assertIn(b"line-39-", content)

    def test_oversized_single_write_is_bounded(self):
        with tempfile.TemporaryFile() as tmp:
            writer = dot_runtime.BoundedLogWriter(tmp.fileno(), max_bytes=256, tail_bytes=64)
            writer.write("A" * 1000 + "END\n")
            size = os.fstat(tmp.fileno()).st_size
            self.assertLessEqual(size, 256)
            tmp.seek(0)
            self.assertIn(b"END\n", tmp.read())

    def test_oserror_disables_without_raising(self):
        with tempfile.TemporaryFile() as tmp:
            writer = dot_runtime.BoundedLogWriter(tmp.fileno(), max_bytes=128, tail_bytes=32)
            with patch("dot_runtime.os.ftruncate", side_effect=OSError("boom")):
                writer.write("x" * 200)
            self.assertTrue(writer.disabled)
            self.assertEqual(writer.write("more"), 4)

    def test_install_bounded_logs_env_parsing(self):
        for bad in ("", "0", "-5", "abc", "١٢٣"):
            self.assertIsNone(dot_runtime.install_bounded_logs({"MUSE_LOG_MAX_BYTES": bad}))
        with self.assertRaises(ValueError):
            dot_runtime.BoundedLogWriter(1, max_bytes=0)


class ScriptHardeningTests(unittest.TestCase):
    def test_no_device_token_in_argv(self):
        for rel in ("duplex/install.sh", "standalone/rollback.sh"):
            text = (REPO / rel).read_text()
            self.assertNotIn('"$tok"', text, rel)
            self.assertNotIn("tok=$(cat /data/rootdot/device.token)", text, rel)
            self.assertNotIn("sys.argv[1]", text.split("device.token")[1][:400] if "device.token" in text else "")

    def test_install_cli_validation(self):
        script = str(REPO / "duplex/install.sh")
        for args in (
            ["--unknown"],
            ["--echod"],
            ["--expect-base-echod", "not-a-sha"],
            ["-badhost"],
            ["--ssh-opt"],
        ):
            r = subprocess.run(["bash", script, *args], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, (args, r.stderr))

    def test_rollback_rejects_symlink_backup_and_unknown_flags(self):
        script = str(REPO / "standalone/rollback.sh")
        r = subprocess.run(["sh", script, "--unknown"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        with tempfile.TemporaryDirectory() as td:
            real = Path(td) / "real"
            link = Path(td) / "link"
            real.mkdir()
            link.symlink_to(real)
            r = subprocess.run(["sh", script, "--dry-run", str(link)], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("symlink", r.stderr)

    def test_provision_preserves_custom_accounts(self):
        src = (REPO / "standalone/provision.sh").read_text()
        start = src.index("ensure_entry() {")
        end = src.index("\nensure_entry etc/passwd")
        func = src[start:end]
        with tempfile.TemporaryDirectory() as td:
            passwd = Path(td) / "passwd"
            passwd.write_text("root:x:0:0:root:/root:/bin/sh\ncustom:x:1001:1001::/home/c:/bin/sh\n")
            cmd = (
                f"set -eu\n{func}\n"
                f"ensure_entry '{passwd}' muse 23170 'muse:x:23170:23170:Muse:/var/lib/musegadget:/sbin/nologin'\n"
                f"ensure_entry '{passwd}' muse 23170 'muse:x:23170:23170:Muse:/var/lib/musegadget:/sbin/nologin'\n"
            )
            subprocess.check_call(["sh", "-c", cmd])
            lines = passwd.read_text().splitlines()
            self.assertEqual(len(lines), 3)
            self.assertIn("custom:x:1001:1001::/home/c:/bin/sh", lines)
            self.assertEqual(sum(1 for ln in lines if ln.startswith("muse:")), 1)

            conflict = Path(td) / "conflict"
            conflict.write_text("other:x:23170:23170::/tmp:/sbin/nologin\n")
            r = subprocess.run(
                ["sh", "-c", f"set -eu\n{func}\nensure_entry '{conflict}' muse 23170 'muse:x:23170:23170::/:/sbin/nologin'"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r.returncode, 0)

            bad_name = Path(td) / "bad_name"
            bad_name.write_text("muse:x:999:999::/tmp:/sbin/nologin\n")
            r = subprocess.run(
                ["sh", "-c", f"set -eu\n{func}\nensure_entry '{bad_name}' muse 23170 'muse:x:23170:23170::/:/sbin/nologin'"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r.returncode, 0)

    def test_refresh_ca_validation(self):
        script = str(REPO / "standalone/refresh-ca.sh")
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.pem"
            bad.write_text("not a certificate\n")
            r = subprocess.run(
                ["bash", script, "--validate-only", "--no-live-verify", "--ca-file", str(bad)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r.returncode, 0)

            r = subprocess.run(["bash", script, "-badhost"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)

            r = subprocess.run(
                ["bash", script, "--validate-only", "--no-live-verify", "--ca-file", "/etc/ssl/certs/ca-certificates.crt"],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("CA bundle OK", r.stdout)
