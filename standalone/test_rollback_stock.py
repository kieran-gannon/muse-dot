"""Regression tests for the pre-install stock TECHO5 rollback helper."""
import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROLLBACK = REPO / "standalone/rollback-stock.sh"
BACKUP_FILES = [("echod", 0o755), ("inittab", 0o644), ("state.json", 0o600)]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_fake_stat_bin(bin_dir: Path, owner="0:0", per_path=None):
    """Fake stat reporting owner 0:0 (or overrides) for %u:%g %a queries."""
    per_path = per_path or {}
    cases = "\n".join(
        f'    "{path}") echo "{ov}" ;;' for path, ov in per_path.items()
    )
    script = (
        "#!/bin/sh\n"
        'if [ "$1" = "-c" ] && [ "$2" = "%u:%g %a" ]; then\n'
        '  case "$3" in\n'
        f"{cases}\n"
        '    *) m=$(/usr/bin/stat -c "%a" "$3"); echo "' + owner + ' $m" ;;\n'
        "  esac\n"
        "  exit 0\n"
        "fi\n"
        'exec /usr/bin/stat "$@"\n'
    )
    p = bin_dir / "stat"
    p.write_text(script)
    p.chmod(0o755)


def write_backup(d: Path, entries=None, dir_mode=0o700):
    """Create a stock backup: entries maps name -> (bytes, mode, line_override)."""
    d.mkdir(mode=dir_mode, exist_ok=True)
    os.chmod(d, dir_mode)
    if entries is None:
        entries = {}
        for name, mode in BACKUP_FILES:
            entries[name] = (f"content-of-{name}\n".encode(), mode)
    lines = []
    for name, (data, mode) in entries.items():
        p = d / name
        p.write_bytes(data)
        p.chmod(mode)
        lines.append(f"{sha256(data)}  {name}")
    manifest = d / "SHA256SUMS"
    manifest.write_text("\n".join(lines) + "\n")
    manifest.chmod(0o600)
    return d


class RollbackStockTests(unittest.TestCase):
    def run_rollback(self, args, bin_dir: Path):
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as tf:
            text = ROLLBACK.read_text().replace(
                "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                f"PATH={bin_dir}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                1,
            )
            tf.write(text)
            tmp_script = Path(tf.name)
        try:
            env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin")
            return subprocess.run(
                ["sh", str(tmp_script), *args], capture_output=True, text=True, env=env
            )
        finally:
            tmp_script.unlink(missing_ok=True)

    def test_valid_backup_dry_run(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            backup = write_backup(Path(td) / "backup")
            r = self.run_rollback(["--dry-run", str(backup)], bin_dir)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Verified 3 backup manifest entries", r.stderr)
            self.assertIn("DRY RUN", r.stderr)

    def test_tampered_entry_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            backup = write_backup(Path(td) / "backup")
            (backup / "echod").write_bytes(b"tampered")
            r = self.run_rollback(["--dry-run", str(backup)], bin_dir)
            self.assertEqual(r.returncode, 1)
            self.assertIn("checksum mismatch for echod", r.stderr)

    def test_missing_required_entry(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            entries = {
                "echod": (b"echod", 0o755),
                "inittab": (b"inittab", 0o644),
            }
            backup = write_backup(Path(td) / "backup", entries=entries)
            r = self.run_rollback(["--dry-run", str(backup)], bin_dir)
            self.assertEqual(r.returncode, 1)
            self.assertIn("missing required entry: state.json", r.stderr)

    def test_unexpected_filename_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            backup = write_backup(Path(td) / "backup")
            (backup / "evil").write_text("x")
            with open(backup / "SHA256SUMS", "a") as fh:
                fh.write(f"{sha256(b'x')}  evil\n")
            r = self.run_rollback(["--dry-run", str(backup)], bin_dir)
            self.assertEqual(r.returncode, 1)
            self.assertIn("unexpected filename in SHA256SUMS: evil", r.stderr)

    def test_duplicate_entry_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            backup = write_backup(Path(td) / "backup")
            lines = (backup / "SHA256SUMS").read_text().splitlines()
            (backup / "SHA256SUMS").write_text("\n".join(lines + [lines[0]]) + "\n")
            r = self.run_rollback(["--dry-run", str(backup)], bin_dir)
            self.assertEqual(r.returncode, 1)
            self.assertIn("duplicate entry in SHA256SUMS", r.stderr)

    def test_wrong_backup_directory_owner(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            backup = write_backup(Path(td) / "backup")
            make_fake_stat_bin(bin_dir, owner="1000:1000")
            r = self.run_rollback(["--dry-run", str(backup)], bin_dir)
            self.assertEqual(r.returncode, 1)
            self.assertIn("backup directory must be owned by 0:0", r.stderr)

    def test_group_writable_backup_file_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            backup = write_backup(Path(td) / "backup")
            make_fake_stat_bin(bin_dir, per_path={str(backup / "state.json"): "0:0 666"})
            r = self.run_rollback(["--dry-run", str(backup)], bin_dir)
            self.assertEqual(r.returncode, 1)
            self.assertIn("group/other writable (mode 666)", r.stderr)

    def test_symlinked_backup_file_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            backup = write_backup(Path(td) / "backup")
            (backup / "echod").unlink()
            (backup / "echod").symlink_to("/bin/sh")
            r = self.run_rollback(["--dry-run", str(backup)], bin_dir)
            self.assertEqual(r.returncode, 1)
            self.assertIn("missing, empty, or symlink", r.stderr)

    def test_missing_backup_dir(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            r = self.run_rollback(["--dry-run", str(Path(td) / "nope")], bin_dir)
            self.assertEqual(r.returncode, 1)
            self.assertIn("backup directory not found", r.stderr)


class RollbackStockLiveTests(unittest.TestCase):
    """Execute the live rollback-stock.sh restoration paths inside a temp root."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.addCleanup(self._td.cleanup)

        # Create simulated device filesystem layout.
        for rel in (
            "usr/local/bin",
            "etc",
            "data/misc/echolocal",
            "data/rootdot/muse",
            "data/rootdot/backup",
            "run/techo5",
            "proc",
            "bin",
        ):
            (self.root / rel).mkdir(parents=True, exist_ok=True)

        self.stock_echod = b"stock-echod-binary-v1\n"
        self.stock_inittab = b"::respawn:/usr/local/bin/techo5-run\n"
        self.stock_state = b'{"alarms":[{"id":"a1"}],"timers":[]}\n'
        self.live_state = b'{"alarms":[{"id":"a1"},{"id":"a2"}],"timers":[{"id":"t1"}]}\n'

        self.backup = write_backup(
            self.root / "data/rootdot/backup",
            entries={
                "echod": (self.stock_echod, 0o755),
                "inittab": (self.stock_inittab, 0o644),
                "state.json": (self.stock_state, 0o600),
            },
        )
        (self.root / "usr/local/bin/echod").write_bytes(b"muse-echod-duplex\n")
        (self.root / "usr/local/bin/echod").chmod(0o755)
        (self.root / "usr/local/bin/hey-muse").write_bytes(b"hey-muse\n")
        (self.root / "etc/inittab").write_bytes(
            self.stock_inittab + b"::respawn:/data/rootdot/muse/run link\n"
        )
        (self.root / "data/misc/echolocal/state.json").write_bytes(self.live_state)
        (self.root / "data/rootdot/muse/enabled").write_text("")
        (self.root / "data/rootdot/muse/duplex.enabled").write_text("")
        (self.root / "run/muse-duplex.enabled").write_text("")
        (self.root / "proc/mounts").write_text("")
        # Fake running echod PID 4242 whose exe symlink points at live echod.
        (self.root / "proc/4242").mkdir(parents=True)
        (self.root / "proc/4242/exe").symlink_to(self.root / "usr/local/bin/echod")
        (self.root / "proc/4242/cmdline").write_bytes(b"/usr/local/bin/echod\0")

        self.bin_dir = self.root / "bin"
        self.log = self.root / "calls.log"
        make_fake_stat_bin(self.bin_dir)
        self._install_mock_tools()

    def _install_mock_tools(self):
        mocks = {
            "chown": "#!/bin/sh\necho \"chown $*\" >>\"$MOCK_LOG\"\n",
            "sync": "#!/bin/sh\necho sync >>\"$MOCK_LOG\"\n",
            "sleep": "#!/bin/sh\nexit 0\n",
            "pidof": (
                "#!/bin/sh\n"
                'if [ "$1" = "echod" ]; then\n'
                '  if [ -e "$MOCK_ROOT/echod.running" ]; then echo 4242; exit 0; fi\n'
                '  if [ -e "$MOCK_ROOT/echod.badpid" ]; then echo 9999; exit 0; fi\n'
                "  exit 1\n"
                "fi\n"
                "exit 1\n"
            ),
            "killall": (
                "#!/bin/sh\n"
                'echo "killall $*" >>"$MOCK_LOG"\n'
                'if [ "${2:-}" = "echod" ] || [ "${1:-}" = "echod" ]; then\n'
                '  rm -f "$MOCK_ROOT/echod.running"\n'
                "fi\n"
                "exit 0\n"
            ),
            "kill": (
                "#!/bin/sh\n"
                'echo "kill $*" >>"$MOCK_LOG"\n'
                'if [ "$1" = "-HUP" ] && [ "$2" = "1" ]; then\n'
                '  if [ ! -e "$MOCK_ROOT/run/techo5/hold" ] && [ ! -e "$MOCK_ROOT/echod.stay_down" ]; then\n'
                '    : >"$MOCK_ROOT/echod.running"\n'
                "  fi\n"
                "fi\n"
                "exit 0\n"
            ),
            "umount": (
                "#!/bin/sh\n"
                'echo "umount $*" >>"$MOCK_LOG"\n'
                'if [ -e "$MOCK_ROOT/umount.fail" ]; then exit 1; fi\n'
                'printf "" >"$MOCK_ROOT/proc/mounts"\n'
                "exit 0\n"
            ),
        }
        for name, body in mocks.items():
            p = self.bin_dir / name
            p.write_text(body)
            p.chmod(0o755)
        (self.root / "echod.running").write_text("")

    def run_live(self, args, extra_text_sub=None):
        text = ROLLBACK.read_text()
        r = str(self.root)
        text = text.replace(
            "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            f"PATH={self.bin_dir}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
            f'kill() {{ "{self.bin_dir}/kill" "$@"; }}',
            1,
        )
        for orig, repl in (
            ("/data/rootdot", f"{r}/data/rootdot"),
            ("/usr/local/bin", f"{r}/usr/local/bin"),
            ("/data/misc/echolocal", f"{r}/data/misc/echolocal"),
            ("/etc/inittab", f"{r}/etc/inittab"),
            ("/run/techo5", f"{r}/run/techo5"),
            ("/run/muse-duplex.enabled", f"{r}/run/muse-duplex.enabled"),
            ("/run/muse-", f"{r}/run/muse-"),
            ("/proc/mounts", f"{r}/proc/mounts"),
            ("/proc/$ep/exe", f"{r}/proc/$ep/exe"),
            ("/proc/$_pid/cmdline", f"{r}/proc/$_pid/cmdline"),
        ):
            text = text.replace(orig, repl)
        if extra_text_sub:
            text = extra_text_sub(text)
        script = self.root / "rollback-run.sh"
        script.write_text(text)
        env = {
            "PATH": f"{self.bin_dir}:/usr/bin:/bin",
            "MOCK_ROOT": r,
            "MOCK_LOG": str(self.log),
            "LC_ALL": "C",
        }
        return subprocess.run(
            ["sh", str(script), *args], capture_output=True, text=True, env=env, timeout=30
        )

    def test_rollback_refuses_external_hold_before_disabling_services(self):
        hold = self.root / "run/techo5/hold"
        hold.write_text("maintenance")
        result = self.run_live([str(self.backup)])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(hold.read_text(), "maintenance")
        self.assertTrue((self.root / "data/rootdot/muse/enabled").exists())
        self.assertTrue((self.root / "echod.running").exists())

    def test_live_full_rollback_restores_all_and_clears_hold(self):
        r = self.run_live([str(self.backup)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / "usr/local/bin/echod").read_bytes(), self.stock_echod)
        self.assertEqual((self.root / "etc/inittab").read_bytes(), self.stock_inittab)
        self.assertEqual((self.root / "data/misc/echolocal/state.json").read_bytes(), self.stock_state)
        self.assertFalse((self.root / "usr/local/bin/hey-muse").exists())
        self.assertFalse((self.root / "run/techo5/hold").exists())
        self.assertFalse((self.root / "data/rootdot/muse/enabled").exists())
        self.assertTrue((self.root / "data/rootdot/backup/SHA256SUMS").exists())
        self.assertIn("Stock TECHO5 restored: echod running", r.stderr)

    def test_live_rollback_keep_state_preserves_schedules(self):
        r = self.run_live(["--keep-state", str(self.backup)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / "usr/local/bin/echod").read_bytes(), self.stock_echod)
        self.assertEqual((self.root / "data/misc/echolocal/state.json").read_bytes(), self.live_state)
        self.assertFalse((self.root / "run/techo5/hold").exists())
        self.assertIn("--keep-state", r.stderr)

    def test_live_umount_failure_clears_hold_and_preserves_echod(self):
        dest = f"{self.root}/usr/local/bin/echod"
        (self.root / "proc/mounts").write_text(f"/dev/loop0 {dest} ext4 rw 0 0\n")
        (self.root / "umount.fail").write_text("")
        r = self.run_live([str(self.backup)])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("failed to unmount bind mount", r.stderr)
        self.assertIn("WARNING: cleared", r.stderr)
        self.assertFalse((self.root / "run/techo5/hold").exists())
        # Live echod was not overwritten.
        self.assertEqual((self.root / "usr/local/bin/echod").read_bytes(), b"muse-echod-duplex\n")
        self.assertIn("kill -HUP 1", self.log.read_text())

    def test_live_restore_echod_failure_keeps_hold_with_manual_steps(self):
        # Force failure right inside restore_file echod after ECHOD_DIRTY=1.
        def break_cp(text):
            return text.replace(
                "restore_file echod \"$DEST\" 755",
                "false # simulated copy failure",
                1,
            )

        r = self.run_live([str(self.backup)], extra_text_sub=break_cp)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue((self.root / "run/techo5/hold").exists())
        self.assertIn("Manual recovery:", r.stderr)
        self.assertIn("Original backup preserved at", r.stderr)

    def test_live_echod_restart_timeout_exits_without_stale_hold(self):
        (self.root / "echod.stay_down").write_text("")
        r = self.run_live([str(self.backup)])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("restored echod did not come back", r.stderr)
        self.assertIn("post-restore verification failed", r.stderr)
        self.assertFalse((self.root / "run/techo5/hold").exists())
        self.assertEqual((self.root / "usr/local/bin/echod").read_bytes(), self.stock_echod)

    def test_live_bad_backup_exits_before_touching_hold_or_services(self):
        (self.backup / "inittab").write_bytes(b"corrupted")
        r = self.run_live([str(self.backup)])
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.root / "run/techo5/hold").exists())
        self.assertTrue((self.root / "echod.running").exists())
        self.assertTrue((self.root / "usr/local/bin/hey-muse").exists())
        self.assertFalse(self.log.exists() and "killall" in self.log.read_text())


if __name__ == "__main__":
    unittest.main()
