"""Regression tests for rollback manifest verification and runtime upgrade guards."""
import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROLLBACK = REPO / "standalone/rollback.sh"
INSTALL = REPO / "duplex/install.sh"

RUNTIME_FILES = [
    "run.before",
    "site-dot_audio.py.before",
    "dot_runtime.py.before",
    "duplex-dot_audio.py.before",
    "duplex.py.before",
]
STANDALONE_V010_FILES = [
    "echod-standalone",
    "hey-muse.before",
    "inittab.before",
    "run.before",
    "site-dot_audio.py.before",
    "dot_runtime.py.before",
    "voice.py.before",
    "duplex-dot_audio.py.before",
    "duplex.py.before",
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_fake_stat_bin(bin_dir: Path, owner="0:0", mode_override=None):
    """Create a tiny stat wrapper returning simulated ownership for non-root tests."""
    stat_script = bin_dir / "stat"
    if mode_override is None:
        stat_script.write_text(
            "#!/bin/sh\n"
            f'owner="{owner}"\n'
            'if [ "$1" = "-c" ] && [ "$2" = "%u:%g %a" ]; then\n'
            '  m=$(/usr/bin/stat -c "%a" "$3")\n'
            '  echo "$owner $m"\n'
            "  exit $?\n"
            "fi\n"
            'exec /usr/bin/stat "$@"\n'
        )
    else:
        stat_script.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "-c" ] && [ "$2" = "%u:%g %a" ]; then\n'
            f'  echo "{owner} {mode_override}"\n'
            "  exit 0\n"
            "fi\n"
            'exec /usr/bin/stat "$@"\n'
        )
    stat_script.chmod(0o755)


def write_backup(d: Path, names, dir_mode=0o700):
    d.mkdir(mode=dir_mode, exist_ok=True)
    os.chmod(d, dir_mode)
    lines = []
    for name in names:
        data = f"content-of-{name}\n".encode()
        p = d / name
        p.write_bytes(data)
        p.chmod(0o700 if name.startswith(("run.", "rollback.")) else 0o644)
        lines.append(f"{sha256(data)}  {name}")
    manifest = d / "SHA256SUMS"
    manifest.write_text("\n".join(lines) + "\n")
    manifest.chmod(0o600)


class RollbackManifestTests(unittest.TestCase):
    def run_rollback(self, args, bin_dir: Path):
        env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin")
        # rollback.sh resets PATH internally; test using sh with modified helper lookup
        # by rewriting only the PATH export line inside a temp copy of the script.
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as tf:
            text = ROLLBACK.read_text().replace(
                "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                f"PATH={bin_dir}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                1,
            )
            tf.write(text)
            tmp_script = Path(tf.name)
        try:
            return subprocess.run(["sh", str(tmp_script), *args], capture_output=True, text=True, env=env)
        finally:
            tmp_script.unlink(missing_ok=True)

    def test_valid_v010_standalone_and_minimal_backups(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)

            full = Path(td) / "full"
            write_backup(full, STANDALONE_V010_FILES)
            r = self.run_rollback(["--standalone", "--dry-run", str(full)], bin_dir)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Verified all 9 backup manifest entries", r.stderr)

            minimal = Path(td) / "minimal"
            write_backup(minimal, ["echod-standalone"])
            r = self.run_rollback(["--standalone", "--dry-run", str(minimal)], bin_dir)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Verified all 1 backup manifest entries", r.stderr)

    def test_valid_runtime_backup(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            rt = Path(td) / "rt"
            write_backup(rt, RUNTIME_FILES + ["rollback.sh.before", "voice.py.before"])
            r = self.run_rollback(["--runtime", "--dry-run", str(rt)], bin_dir)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("DRY RUN (runtime)", r.stderr)

    def test_corrupted_python_file_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)
            b = Path(td) / "bak"
            write_backup(b, RUNTIME_FILES)
            (b / "duplex.py.before").write_text("tampered\n")
            r = self.run_rollback(["--runtime", "--dry-run", str(b)], bin_dir)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("checksum mismatch for duplex.py.before", r.stderr)

    def test_missing_required_and_missing_listed_files_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)

            missing_req = Path(td) / "missing_req"
            write_backup(missing_req, [f for f in RUNTIME_FILES if f != "dot_runtime.py.before"])
            r = self.run_rollback(["--runtime", "--dry-run", str(missing_req)], bin_dir)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("missing required entry: dot_runtime.py.before", r.stderr)

            missing_file = Path(td) / "missing_file"
            write_backup(missing_file, RUNTIME_FILES)
            (missing_file / "run.before").unlink()
            r = self.run_rollback(["--runtime", "--dry-run", str(missing_file)], bin_dir)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("missing, empty, or symlink", r.stderr)

    def test_duplicate_unsafe_unexpected_and_malformed_manifests_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)

            cases = [
                ("duplicate", lambda d: (d / "SHA256SUMS").write_text(
                    (d / "SHA256SUMS").read_text() + (d / "SHA256SUMS").read_text().splitlines()[0] + "\n"
                ), "duplicate entry"),
                ("traversal", lambda d: (d / "SHA256SUMS").write_text(
                    "a" * 64 + "  ../evil\n"
                ), "unsafe filename"),
                ("absolute", lambda d: (d / "SHA256SUMS").write_text(
                    "a" * 64 + "  /etc/passwd\n"
                ), "unsafe filename"),
                ("unexpected", lambda d: (d / "SHA256SUMS").write_text(
                    "a" * 64 + "  evil.sh\n"
                ), "unexpected filename"),
                ("bad_hash", lambda d: (d / "SHA256SUMS").write_text(
                    "A" * 64 + "  run.before\n"
                ), "invalid digest"),
                ("single_space", lambda d: (d / "SHA256SUMS").write_text(
                    "a" * 64 + " run.before\n"
                ), "malformed separator"),
                ("blank_line", lambda d: (d / "SHA256SUMS").write_text(
                    "\n" + (d / "SHA256SUMS").read_text()
                ), "blank line"),
                ("unverified_extra", lambda d: (
                    (d / "voice.py.before").write_text("sneaky\n")
                ), "unverified file present"),
            ]
            for label, mutate, expected_err in cases:
                with self.subTest(case=label):
                    d = Path(td) / label
                    write_backup(d, RUNTIME_FILES)
                    mutate(d)
                    r = self.run_rollback(["--runtime", "--dry-run", str(d)], bin_dir)
                    self.assertNotEqual(r.returncode, 0, label)
                    self.assertIn(expected_err, r.stderr, (label, r.stderr))

    def test_symlink_writable_and_wrong_owner_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            make_fake_stat_bin(bin_dir)

            sym = Path(td) / "sym"
            write_backup(sym, RUNTIME_FILES)
            target = Path(td) / "target.py"
            target.write_text("x\n")
            (sym / "duplex.py.before").unlink()
            (sym / "duplex.py.before").symlink_to(target)
            r = self.run_rollback(["--runtime", "--dry-run", str(sym)], bin_dir)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("symlink", r.stderr)

            writable = Path(td) / "writable"
            write_backup(writable, RUNTIME_FILES)
            os.chmod(writable / "duplex.py.before", 0o666)
            r = self.run_rollback(["--runtime", "--dry-run", str(writable)], bin_dir)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("group/other writable", r.stderr)

            open_dir = Path(td) / "open_dir"
            write_backup(open_dir, RUNTIME_FILES, dir_mode=0o755)
            r = self.run_rollback(["--runtime", "--dry-run", str(open_dir)], bin_dir)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("no group/other access", r.stderr)

            bad_owner_bin = Path(td) / "bad_owner_bin"
            bad_owner_bin.mkdir()
            make_fake_stat_bin(bad_owner_bin, owner="1000:1000")
            owned = Path(td) / "owned"
            write_backup(owned, RUNTIME_FILES)
            r = self.run_rollback(["--runtime", "--dry-run", str(owned)], bad_owner_bin)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("must be owned by 0:0", r.stderr)


class RuntimeUpgradeFlowTests(unittest.TestCase):
    def test_runtime_only_mode_does_not_require_echod_or_go(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            log = Path(td) / "ssh.log"
            fake_ssh = bin_dir / "ssh"
            fake_ssh.write_text(
                "#!/bin/sh\n"
                f'echo "$@" >>"{log}"\n'
                "cat >/dev/null\n"
                "exit 0\n"
            )
            fake_ssh.chmod(0o755)
            # Point --echod to a nonexistent file to prove --runtime-only skips it.
            env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin")
            r = subprocess.run(
                ["bash", str(INSTALL), "root@dot.local", "--runtime-only", "--dry-run",
                 "--echod", str(Path(td) / "missing-echod")],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=15,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("runtime_only=1", r.stdout)
            self.assertIn("DRY RUN complete", r.stdout)
            self.assertIn("RUNTIME_ONLY='1'", log.read_text())

    def test_service_matching_and_supervisor_order(self):
        for script in (INSTALL, ROLLBACK):
            text = script.read_text()
            match = next(line.split("| ", 1)[1].split(";", 1)[0]
                         for line in text.splitlines() if 'grep -qF ' in line and '$_needle' in line)
            for mode in ("link", "voice"):
                needle = "-m dot_runtime " + mode
                result = subprocess.run(["sh", "-c", '_needle=$1; ' + match, "sh", needle],
                                        input="python3 -IBu " + needle, text=True)
                self.assertEqual(result.returncode, 0)
        install = INSTALL.read_text()
        self.assertLess(install.index('install_file "$STAGE/run"'), install.index("stop_verified duplex"))
        rollback = ROLLBACK.read_text()
        self.assertLess(rollback.index("restore_file run.before"), rollback.index("stop_verified_service duplex"))

    def test_install_script_has_atomic_hold_and_dual_backup_contracts(self):
        text = INSTALL.read_text()
        self.assertIn("STANDALONE_BACKUP=/data/rootdot/muse-rollback", text)
        self.assertIn("RUNTIME_BACKUP=/data/rootdot/muse-runtime-rollback", text)
        self.assertIn("HOLD_ENABLED=$MUSE/.enabled.upgrade-hold", text)
        self.assertIn("MUSE_LOG_MAX_BYTES=262144", text)
        self.assertIn('rollback.sh" --runtime --force "$RUNTIME_BACKUP"', text)
        self.assertIn('rollback.sh" --standalone --force "$STANDALONE_BACKUP"', text)
        self.assertIn('rollback.sh" --standalone --dry-run "$STANDALONE_BACKUP"', text)
        self.assertIn("RUNTIME_UPGRADE_OK", text)
        for svc in ("link", "voice", "duplex"):
            self.assertIn(f'verified_pid {svc} ', text)

    def test_runtime_upgrade_abort_on_ssh_failure_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            calls = Path(td) / "calls"
            fake_ssh = bin_dir / "ssh"
            # Succeed preflight + stage (calls 1..3), fail deploy (call 4).
            fake_ssh.write_text(
                "#!/bin/sh\n"
                f'n=$(wc -l <"{calls}" 2>/dev/null || echo 0)\n'
                f'echo call >>"{calls}"\n'
                "cat >/dev/null\n"
                'if [ "$n" -ge 3 ]; then echo "simulated failure" >&2; exit 1; fi\n'
                "exit 0\n"
            )
            fake_ssh.chmod(0o755)
            env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin")
            r = subprocess.run(
                ["bash", str(INSTALL), "root@dot.local", "--runtime-only"],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=15,
            )
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("simulated failure", r.stderr)
            self.assertNotIn("RUNTIME_UPGRADE_OK", r.stdout)
