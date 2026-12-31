"""CLI validation and dry-run tests for the unified fresh installer."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent
INSTALL = REPO / "install.sh"
BASH = shutil.which("bash") or "/bin/bash"

SSH_STUB = """#!/bin/sh
log="$FAKE_SSH_LOG"
printf '%s\\n' "$*" >>"$log"
cat >>"${log}.stdin"
exit "${FAKE_SSH_EXIT:-0}"
"""

GO_STUB = """#!/bin/sh
if [ "$1" = "version" ]; then echo "go version go%s linux/amd64"; exit 0; fi
exit 0
"""

ZIG_STUB = """#!/bin/sh
if [ "$1" = "version" ]; then echo "%s"; exit 0; fi
exit 0
"""

FAKE_CA = "-----BEGIN CERTIFICATE-----\nMIIBfake\n-----END CERTIFICATE-----\n"


def make_tool_path(base: Path, extra: dict | None = None, include_ssh: bool = True) -> Path:
    """Create a PATH directory with only the tools the installer needs."""
    bindir = base / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    tools = [
        "python3", "tar", "sha256sum", "git", "grep", "sed", "awk", "cat",
        "mktemp", "rm", "mkdir", "cp", "find", "sort", "dirname", "basename",
        "env", "sh",
    ]
    for tool in tools:
        src = shutil.which(tool)
        if src and not (bindir / tool).exists():
            (bindir / tool).symlink_to(src)
    if include_ssh and not (bindir / "ssh").exists():
        (bindir / "ssh").write_text(SSH_STUB)
        (bindir / "ssh").chmod(0o755)
    for name, body in (extra or {}).items():
        target = bindir / name
        if target.exists() or target.is_symlink():
            target.unlink()
        target.write_text(body)
        target.chmod(0o755)
    return bindir


def make_pair_dir(base: Path, files=None, ca=True) -> Path:
    d = base / "pair"
    d.mkdir(parents=True, exist_ok=True)
    default = {
        "identity.json": '{"id":"test"}',
        "pairing.json": '{"token":"test"}',
        "sdk_token": "sdk-token",
    }
    if files is not None:
        default = files
    for name, body in default.items():
        (d / name).write_text(body)
    if ca:
        (d / "muse-ca.pem").write_text(FAKE_CA)
    return d


def make_repo(base: Path, artifacts=True) -> Path:
    repo = base / "repo"
    repo.mkdir()
    shutil.copy(INSTALL, repo / "install.sh")
    if artifacts:
        for rel in ("local/ww/echod", "local/ww/echod-duplex", "local/ww/arm/hey-muse"):
            p = repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"fake-binary")
    return repo


class InstallCliTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.ssh_log = self.td / "ssh.log"
        self.addCleanup(self._td.cleanup)

    def run_install(self, args, repo=None, extra_env=None, extra_tools=None, include_ssh=True):
        bindir = make_tool_path(self.td, extra=extra_tools, include_ssh=include_ssh)
        env = {
            "PATH": str(bindir),
            "HOME": str(self.td),
            "FAKE_SSH_LOG": str(self.ssh_log),
            "LC_ALL": "C",
        }
        if extra_env:
            env.update(extra_env)
        cwd = repo or self.td
        return subprocess.run(
            [BASH, str((repo or REPO) / "install.sh"), *args],
            capture_output=True, text=True, env=env, cwd=cwd, timeout=60,
        )

    def test_help(self):
        r = self.run_install(["--help"], repo=REPO)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--pair-dir", r.stdout)
        self.assertIn("Usage:", r.stdout)

    def test_missing_pair_dir_option(self):
        r = self.run_install(["root@dot.local"])
        self.assertEqual(r.returncode, 2)
        self.assertIn("--pair-dir is required", r.stderr)

    def test_missing_target(self):
        r = self.run_install(["--pair-dir", str(make_pair_dir(self.td))])
        self.assertEqual(r.returncode, 2)
        self.assertIn("pass target as first argument", r.stderr)

    def test_missing_pair_file(self):
        pair = make_pair_dir(self.td, files={"identity.json": "{}", "pairing.json": "{}"})
        r = self.run_install(["root@dot.local", "--pair-dir", str(pair)])
        self.assertEqual(r.returncode, 2)
        self.assertIn("sdk_token", r.stderr)

    def test_rejected_pairing(self):
        pair = make_pair_dir(self.td)
        (pair / "rejected.json").write_text("{}")
        r = self.run_install(["root@dot.local", "--pair-dir", str(pair)])
        self.assertEqual(r.returncode, 2)
        self.assertIn("rejected.json", r.stderr)

    def test_missing_ca_bundle(self):
        pair = make_pair_dir(self.td, ca=False)
        r = self.run_install(["root@dot.local", "--pair-dir", str(pair)])
        self.assertEqual(r.returncode, 2)
        self.assertIn("no CA bundle found", r.stderr)

    def test_invalid_timezone_name(self):
        pair = make_pair_dir(self.td)
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--timezone", "Not/AZone"]
        )
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown IANA timezone", r.stderr)

    def test_invalid_timezone_characters(self):
        pair = make_pair_dir(self.td)
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--timezone", "Europe/London;id"]
        )
        self.assertEqual(r.returncode, 2)
        self.assertIn("invalid characters in timezone", r.stderr)

    def test_unknown_option(self):
        r = self.run_install(["root@dot.local", "--nope"])
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown option", r.stderr)

    def test_dry_run_uses_only_remote_preflight(self):
        repo = make_repo(self.td)
        pair = make_pair_dir(self.td)
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--dry-run"], repo=repo
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("DRY RUN complete", r.stdout)
        self.assertIn("=== Remote preflight ===", r.stdout)
        lines = self.ssh_log.read_text().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("root@dot.local sh -s", lines[0])
        self.assertIn("ntp-set", self.ssh_log.with_name("ssh.log.stdin").read_text())
        self.assertFalse((repo / "local/sdk").exists())

    def test_dry_run_remote_preflight_failure(self):
        repo = make_repo(self.td)
        pair = make_pair_dir(self.td)
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--dry-run"],
            repo=repo, extra_env={"FAKE_SSH_EXIT": "1"},
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("DRY RUN complete", r.stdout)

    def test_go_version_mismatch_rejected(self):
        repo = make_repo(self.td, artifacts=False)
        pair = make_pair_dir(self.td)
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--dry-run"],
            repo=repo,
            extra_tools={"go": GO_STUB % "1.21.0", "zig": ZIG_STUB % "0.13.0"},
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn("Go 1.27.x required", r.stderr)

    def test_zig_version_mismatch_rejected(self):
        repo = make_repo(self.td, artifacts=False)
        (repo / "local/ww").mkdir(parents=True)
        (repo / "local/ww/echod").write_bytes(b"fake")
        (repo / "local/ww/echod-duplex").write_bytes(b"fake")
        pair = make_pair_dir(self.td)
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--dry-run"],
            repo=repo,
            extra_tools={"zig": ZIG_STUB % "0.16.0"},
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn("Zig 0.13.0 required", r.stderr)

    def test_sdk_checkout_wrong_revision_rejected(self):
        repo = make_repo(self.td)
        sdk = repo / "local/sdk"
        sdk.mkdir(parents=True)
        git_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.td),
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
        }
        subprocess.run(["git", "-C", str(sdk), "init", "-q"], check=True, env=git_env)
        (sdk / "README").write_text("x")
        subprocess.run(["git", "-C", str(sdk), "add", "README"], check=True, env=git_env)
        subprocess.run(["git", "-C", str(sdk), "commit", "-qm", "x"], check=True, env=git_env)
        pair = make_pair_dir(self.td)
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--dry-run"], repo=repo
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn("not the pinned revision", r.stderr)

    def test_dry_run_accepts_ca_bundle_override(self):
        repo = make_repo(self.td)
        pair = make_pair_dir(self.td, ca=False)
        ca = self.td / "bundle.crt"
        ca.write_text(FAKE_CA)
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--ca-bundle", str(ca), "--dry-run"],
            repo=repo,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("bundle.crt (1 certificates)", r.stdout)


if __name__ == "__main__":
    unittest.main()
