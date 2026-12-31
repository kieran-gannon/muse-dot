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


if __name__ == "__main__":
    unittest.main()
