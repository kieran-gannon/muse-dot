"""CLI validation and dry-run tests for the unified fresh installer."""
import json
import os
import shutil
import shlex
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
if [ -n "${FAKE_SSH_STDOUT:-}" ]; then
  printf '%s\\n' "$FAKE_SSH_STDOUT"
fi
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
    (repo / "standalone").mkdir()
    shutil.copy(REPO / "standalone/check_schedules.py", repo / "standalone")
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
            stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, cwd=cwd, timeout=30,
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
            ["root@dot.local", "--pair-dir", str(pair), "--dry-run"],
            repo=repo,
            extra_env={"FAKE_SSH_STDOUT": '{"alarms":[],"timers":[]}'},
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("DRY RUN complete", r.stdout)
        self.assertIn("=== [2/7] Remote preflight ===", r.stdout)
        lines = self.ssh_log.read_text().splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("root@dot.local sh -s", lines[0])
        self.assertIn("cat /data/misc/echolocal/state.json", lines[1])
        self.assertIn("ntp-set", self.ssh_log.with_name("ssh.log.stdin").read_text())
        self.assertFalse((repo / "local/sdk").exists())

    def test_malformed_pairing_json_rejected(self):
        pair = make_pair_dir(self.td, files={
            "identity.json": "{not-json",
            "pairing.json": '{"token":"test"}',
            "sdk_token": "sdk-token",
        })
        r = self.run_install(["root@dot.local", "--pair-dir", str(pair)])
        self.assertEqual(r.returncode, 2)
        self.assertIn("identity.json is not valid JSON", r.stderr)

    def test_empty_pairing_object_rejected(self):
        pair = make_pair_dir(self.td, files={
            "identity.json": "{}",
            "pairing.json": '{"token":"test"}',
            "sdk_token": "sdk-token",
        })
        r = self.run_install(["root@dot.local", "--pair-dir", str(pair)])
        self.assertEqual(r.returncode, 2)
        self.assertIn("non-empty JSON object", r.stderr)

    def test_multiline_sdk_token_rejected(self):
        pair = make_pair_dir(self.td, files={
            "identity.json": '{"id":"test"}',
            "pairing.json": '{"token":"test"}',
            "sdk_token": "line1\nline2\n",
        })
        r = self.run_install(["root@dot.local", "--pair-dir", str(pair)])
        self.assertEqual(r.returncode, 2)
        self.assertIn("single-line token", r.stderr)

    def test_imminent_stock_timer_rejected_unless_forced(self):
        repo = make_repo(self.td)
        pair = make_pair_dir(self.td)
        imminent = '{"alarms":[],"timers":[{"state":"running","remaining_seconds":30}]}'
        r = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--dry-run"],
            repo=repo, extra_env={"FAKE_SSH_STDOUT": imminent},
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("due within 2 minutes", r.stderr)
        r2 = self.run_install(
            ["root@dot.local", "--pair-dir", str(pair), "--dry-run", "--force-schedules"],
            repo=repo, extra_env={"FAKE_SSH_STDOUT": imminent},
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)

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
            extra_env={"FAKE_SSH_STDOUT": '{"alarms":[],"timers":[]}'},
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("bundle.crt (1 certificates)", r.stdout)


# Stateful fake SSH server executing the actual remote shell blocks emitted by install.sh
# inside an isolated temporary root filesystem.
E2E_SSH = r"""#!/usr/bin/env python3
import json, os, re, shutil, subprocess, sys
from pathlib import Path

root = Path(os.environ["SIM_ROOT"])
state_file = root / ".sim_state.json"
sim = json.loads(state_file.read_text()) if state_file.exists() else {}
fail_phase = os.environ.get("SIM_FAIL_PHASE", "")
owner_db_path = root / ".owner.json"
owner_db = json.loads(owner_db_path.read_text()) if owner_db_path.exists() else {}

args = sys.argv[1:]
# Strip options up to "-- <target> <cmd>"
if "--" in args:
    i = args.index("--")
    cmd = " ".join(args[i + 2:])
else:
    cmd = args[-1]

call_log = root / ".ssh_calls.log"
with call_log.open("a") as fh:
    fh.write(cmd.replace("\n", " ")[:180] + "\n")

def rewrite(text: str) -> str:
    r = str(root)
    text = text.replace(
        "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        f"PATH={r}/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
        f'kill() {{ "{r}/bin/kill" "$@"; }}',
    )
    # Rewrite hardcoded device paths (avoid rewriting relative paths like root/etc/...).
    for src, dst in (
        ("/data/rootdot", f"{r}/data/rootdot"),
        ("/data/misc/echolocal", f"{r}/data/misc/echolocal"),
        ("/data/techo5-linux", f"{r}/data/techo5-linux"),
        ("/usr/local/bin", f"{r}/usr/local/bin"),
        ("/etc/inittab", f"{r}/etc/inittab"),
        ("/etc/apk", f"{r}/etc/apk"),
        ("/etc/resolv.conf", f"{r}/etc/resolv.conf"),
        ("/etc/passwd", f"{r}/etc/passwd"),
        ("/etc/group", f"{r}/etc/group"),
        ("/run/techo5", f"{r}/run/techo5"),
        ("/run/muse-", f"{r}/run/muse-"),
        ("/proc/mounts", f"{r}/proc/mounts"),
        ("/proc/$ep/exe", f"{r}/proc/$ep/exe"),
        ("/proc/$_pid/cmdline", f"{r}/proc/$_pid/cmdline"),
        ("/bin/busybox.static usleep 250000", "true"),
    ):
        if src.startswith("/"):
            text = re.sub(r'(?<![A-Za-z0-9_./$-])' + re.escape(src), dst, text)
        else:
            text = text.replace(src, dst)
    # Rewrite inline Python chroot verification so it executes against SIM_ROOT.
    if 'chroot "$CHROOT" /usr/bin/python3 -IB -' in text:
        text = text.replace('chroot "$CHROOT" /usr/bin/python3 -IB -', f'{sys.executable} -')
        text = text.replace('"/run/musegadget/musegadget.sock"', f'"{r}/data/rootdot/muse/root/run/musegadget/musegadget.sock"')
        text = text.replace('"/usr/lib/python3.14/site-packages"', f'"{r}/data/rootdot/muse/root/usr/lib/python3.14/site-packages"')
    return text

def save_sim():
    state_file.write_text(json.dumps(sim))

# Identify phase for fault injection / simulated events.
if "cat /data/misc/echolocal/state.json" == cmd.strip():
    if fail_phase == "late_timer" and (root / "data/rootdot/backup.initial/SHA256SUMS").exists():
        from datetime import datetime, timedelta, timezone
        due = (datetime.now(timezone.utc) + timedelta(seconds=45)).isoformat()
        print(json.dumps({"timers":{"local":[{"finish":due}]}}))
        sys.exit(0)
    sys.stdout.buffer.write((root / "data/misc/echolocal/state.json").read_bytes())
    sys.exit(0)
if "cat /data/rootdot/backup/state.json" == cmd.strip():
    sys.stdout.buffer.write((root / "data/rootdot/backup/state.json").read_bytes())
    sys.exit(0)

data = sys.stdin.buffer.read()
text = data.decode("utf-8", "replace")

if fail_phase == "transfer" and "cd /data/rootdot/stage && tar xf -" in cmd:
    sys.stderr.write("SIMULATED: interrupted payload transfer\n")
    sys.exit(255)
if fail_phase == "alpine" and "apk --root" in text:
    os.environ["SIM_APK_FAIL"] = "1"
if fail_phase == "post_stop" and "FINAL_BACKUP_OK" in text:
    # Stop echod under hold then fail while saving final state.json.
    text = text.replace("cp -p /data/misc/echolocal/state.json state.json", "echo SIMULATED_POST_STOP_FAIL >&2; exit 1")
if fail_phase == "startup" and "SUPERVISION_OK" in text:
    text = text.replace('while [ "$n" -lt 60 ]; do', 'while [ "$n" -lt 1 ]; do')
    os.environ["SIM_SUPERVISION_FAIL"] = "1"
if fail_phase == "concurrent_claim" and "mkdir -m 700 /data/rootdot" in text:
    (root / "data/rootdot").mkdir(parents=True, exist_ok=True)
    (root / "data/rootdot/keep.txt").write_text("do-not-delete")
if fail_phase == "mismatch_tx" and "TXCLEAN" not in text and "mkdir -m 700 /data/rootdot" in text:
    # After claiming, corrupt marker to simulate another installer owning it before cleanup.
    sim["corrupt_marker"] = True
    save_sim()
if fail_phase == "mismatch_tx" and "cd /data/rootdot/stage && tar xf -" in cmd:
    (root / "data/rootdot/.muse-install-tx").write_text("other-installer-tx\n")
    sys.stderr.write("SIMULATED: transfer fail with foreign marker\n")
    sys.exit(1)
if fail_phase == "external_hold" and 'rollback-stock.sh" rollback-stock.sh' in text:
    (root / "run/techo5/hold").write_text("")
if fail_phase == "late_hold" and "FINAL_BACKUP_OK" in text:
    (root / "run/techo5/hold").write_text("external")
if fail_phase == "manifest_gap" and "FINAL_BACKUP_OK" in text:
    text = text.replace("mv backup.next backup", "echo SIMULATED_PUBLISH_FAIL >&2; exit 1")
if fail_phase in ("late_schedule", "manifest_gap") and "FINAL_BACKUP_OK" in text:
    # Simulate a user adding an alarm right before echod stops.
    p = root / "data/misc/echolocal/state.json"
    st = json.loads(p.read_text())
    st["alarms"].append({"id": "late-alarm", "enabled": True})
    p.write_text(json.dumps(st))

env = dict(os.environ)
env["PATH"] = f"{root}/bin:/usr/bin:/bin"
env["SIM_ROOT"] = str(root)
env["SIM_OWNER_DB"] = str(owner_db_path)

# Binary tar transfer commands: run cmd with binary stdin directly.
if "tar xf -" in cmd:
    is_pair = "pair-import" in cmd
    target_rel = "data/rootdot/stage" if "stage" in cmd else ("data/rootdot/pair-import" if is_pair else "data/rootdot/config")
    # Run the rewritten shell command with raw tar bytes on stdin.
    rc = subprocess.run(["sh", "-c", rewrite(cmd)], input=data, env=env).returncode
    if rc == 0:
        # Simulate tar preserving build-machine non-root UID/GID (1000:1000) BEFORE chown ran,
        # and verify chown was actually called on the extracted dir.
        target = root / target_rel
        for f in target.rglob("*"):
            if f.is_file():
                rel = str(f.relative_to(root))
                if rel not in owner_db:
                    owner_db[rel] = "1000:1000"
        owner_db_path.write_text(json.dumps(owner_db))
    sys.exit(rc)

# Standard heredoc / inline command execution.
is_heredoc = cmd.strip().endswith(("sh -s", "sh -se"))
if is_heredoc:
    rewritten_cmd = rewrite(cmd)
    rewritten_body = rewrite(text)
    if "sh /data/rootdot/backup/rollback-stock.sh" in cmd:
        sys.exit(subprocess.run(["sh", "-c", rewritten_cmd], env=env).returncode)
    proc = subprocess.run(["sh", "-c", rewritten_cmd], input=rewritten_body, text=True, env=env)
else:
    rewritten_cmd = rewrite(cmd)
    if "rollback-stock.sh" in cmd:
        rb = root / "data/rootdot/backup/rollback-stock.sh"
        if rb.exists():
            rb.write_text(rewrite(rb.read_text()))
    proc = subprocess.run(["sh", "-c", rewritten_cmd], input=text, text=True, env=env)

# After standalone apply starts echod, ensure simulated echod.log & muse_name/dot.list work.
if "STANDALONE_OK" in text and proc.returncode == 0:
    sim["echod_sha"] = re.search(r"ECHOD_SHA='([^']+)'", cmd).group(1) if "ECHOD_SHA=" in cmd else ""
    save_sim()

sys.exit(proc.returncode)
"""


def make_e2e_mocks(root: Path):
    """Build mocked BusyBox/TECHO5 tools inside root/bin."""
    bindir = root / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    # Symlink standard POSIX utilities.
    for tool in (
        "sh", "tar", "sha256sum", "grep", "sed", "awk", "cat", "cp", "mv", "rm",
        "mkdir", "rmdir", "chmod", "find", "sort", "date", "dirname", "basename",
        "head", "tail", "tr", "printf", "test", "touch", "env", "python3",
    ):
        src = shutil.which(tool)
        if src and not (bindir / tool).exists():
            (bindir / tool).symlink_to(src)

    # Optional ARM user-mode run. Never change host binaries or symlink targets.
    arm = os.environ.get("MUSE_TEST_ARM_BUSYBOX")
    if arm:
        qemu = shutil.which("qemu-arm-static") or shutil.which("qemu-arm")
        if not qemu:
            raise RuntimeError("MUSE_TEST_ARM_BUSYBOX requires qemu-arm-static or qemu-arm")
        binary = bindir / "busybox"
        shutil.copyfile(arm, binary)
        binary.chmod(0o700)
        for tool in ("sh", "ln", "tar", "sha256sum", "grep", "chmod", "cp", "awk", "cat", "mkdir"):
            wrapper = bindir / tool
            wrapper.unlink(missing_ok=True)
            argv = shlex.join([qemu, str(binary), tool])
            wrapper.write_text(f'#!/bin/sh\nexec {argv} "$@"\n')
            wrapper.chmod(0o700)

    # Mock uname, df, apk, pidof, kill, killall, sync, sleep, netstat, chown, stat, umount.
    (bindir / "uname").write_text("#!/bin/sh\necho armv7l\n")
    (bindir / "df").write_text(
        "#!/bin/sh\n"
        'if [ -n "${SIM_LOW_DISK:-}" ]; then echo "Filesystem 1K-blocks Used Available Use% Mounted on"; echo "dev 100000 95000 5000 95% $2"; exit 0; fi\n'
        'echo "Filesystem 1K-blocks Used Available Use% Mounted on"\n'
        'echo "dev 1000000 100000 900000 10% $2"\n'
    )
    (bindir / "apk").write_text(
        "#!/bin/sh\n"
        'if [ -n "${SIM_APK_FAIL:-}" ]; then echo "ERROR: apk failed" >&2; exit 1; fi\n'
        'case "$*" in *--root*) r=$(echo "$*" | sed -n "s/.*--root \\([^ ]*\\).*/\\1/p"); mkdir -p "$r/usr/lib/python3.14/site-packages";; esac\n'
        "exit 0\n"
    )
    (bindir / "pidof").write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        '  echod) [ -e "$SIM_ROOT/echod.running" ] && { echo 100; exit 0; } ;;\n'
        '  hey-muse) [ -e "$SIM_ROOT/hey.running" ] && { echo 200; exit 0; } ;;\n'
        "esac\n"
        "exit 1\n"
    )
    (bindir / "killall").write_text(
        "#!/bin/sh\n"
        'for a in "$@"; do\n'
        '  [ "$a" = "echod" ] && rm -f "$SIM_ROOT/echod.running"\n'
        "done\n"
        "exit 0\n"
    )
    (bindir / "kill").write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-0" ]; then exit 0; fi\n'
        'if [ "$1" = "-HUP" ] && [ "$2" = "1" ]; then\n'
        '  if [ ! -e "$SIM_ROOT/run/techo5/hold" ]; then\n'
        '    : >"$SIM_ROOT/echod.running"\n'
        '    : >"$SIM_ROOT/hey.running"\n'
        '    ln -sf "$SIM_ROOT/usr/local/bin/echod" "$SIM_ROOT/proc/100/exe"\n'
        '    echo "wake word ready id=hey_muse" >>"$SIM_ROOT/data/techo5-linux/echod.log"\n'
        "  fi\n"
        '  if [ -e "$SIM_ROOT/data/rootdot/muse/enabled" ] && [ -z "${SIM_SUPERVISION_FAIL:-}" ]; then\n'
        '    echo 301 >"$SIM_ROOT/run/muse-link.pid"\n'
        '    echo 302 >"$SIM_ROOT/run/muse-voice.pid"\n'
        '    mkdir -p "$SIM_ROOT/data/rootdot/muse/root/run/musegadget"\n'
        '    python3 -c \'import socket,os; p=os.environ["SIM_ROOT"]+"/data/rootdot/muse/root/run/musegadget/musegadget.sock"; os.path.exists(p) or socket.socket(socket.AF_UNIX).bind(p)\'\n'
        "  fi\n"
        "fi\n"
        "exit 0\n"
    )
    (bindir / "sync").write_text("#!/bin/sh\nexit 0\n")
    (bindir / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (bindir / "umount").write_text("#!/bin/sh\nexit 0\n")
    (bindir / "netstat").write_text(
        "#!/bin/sh\n"
        'if [ -e "$SIM_ROOT/data/rootdot/muse/enabled" ] && [ -z "${SIM_SUPERVISION_FAIL:-}" ]; then\n'
        '  echo "tcp 0 0 127.0.0.1:8792 0.0.0.0:* LISTEN"\n'
        '  echo "tcp 0 0 127.0.0.1:8765 0.0.0.0:* LISTEN"\n'
        "fi\n"
        "exit 0\n"
    )
    # Propagate simulated ownership across mv so renamed files keep their chown owner.
    (bindir / "mv").unlink()
    (bindir / "mv").write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, shutil, sys\n"
        "from pathlib import Path\n"
        "args = [a for a in sys.argv[1:] if not a.startswith('-')]\n"
        "if len(args) >= 2:\n"
        "    root = Path(os.environ['SIM_ROOT'])\n"
        "    db_p = Path(os.environ['SIM_OWNER_DB'])\n"
        "    db = json.loads(db_p.read_text()) if db_p.exists() else {}\n"
        "    dst = Path(args[-1])\n"
        "    for src_s in args[:-1]:\n"
        "        src = Path(src_s)\n"
        "        target = (dst / src.name) if dst.is_dir() else dst\n"
        "        shutil.move(str(src), str(target))\n"
        "        try:\n"
        "            srel = str(src.resolve().relative_to(root))\n"
        "            trel = str(target.resolve().relative_to(root))\n"
        "            if srel in db:\n"
        "                db[trel] = db.pop(srel)\n"
        "        except ValueError:\n"
        "            pass\n"
        "    db_p.write_text(json.dumps(db))\n"
        "else:\n"
        "    os.execv('/usr/bin/mv', ['/usr/bin/mv', *sys.argv[1:]])\n"
    )
    # Record every chown invocation into JSON owner map (supports -R).
    (bindir / "chown").write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "root = Path(os.environ['SIM_ROOT'])\n"
        "db_p = Path(os.environ['SIM_OWNER_DB'])\n"
        "db = json.loads(db_p.read_text()) if db_p.exists() else {}\n"
        "args = sys.argv[1:]\n"
        "rec = False\n"
        "if args and args[0] == '-R':\n"
        "    rec = True\n"
        "    args = args[1:]\n"
        "owner = args[0]\n"
        "for target in args[1:]:\n"
        "    p = Path(target).resolve()\n"
        "    if not p.exists():\n"
        "        continue\n"
        "    items = [p]\n"
        "    if rec and p.is_dir():\n"
        "        items += list(p.rglob('*'))\n"
        "    for it in items:\n"
        "        try:\n"
        "            db[str(it.relative_to(root))] = owner\n"
        "        except ValueError:\n"
        "            pass\n"
        "db_p.write_text(json.dumps(db))\n"
    )
    # Track simulated ownership in stat -c "%u:%g %a".
    (bindir / "stat").write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "if len(sys.argv) == 4 and sys.argv[1] == '-c' and sys.argv[2] == '%u:%g %a':\n"
        "    root = Path(os.environ['SIM_ROOT'])\n"
        "    db_p = Path(os.environ['SIM_OWNER_DB'])\n"
        "    db = json.loads(db_p.read_text()) if db_p.exists() else {}\n"
        "    p = Path(sys.argv[3])\n"
        "    mode = oct(p.lstat().st_mode & 0o777)[2:]\n"
        "    try:\n"
        "        owner = db.get(str(p.resolve().relative_to(root)), '0:0')\n"
        "    except ValueError:\n"
        "        owner = '0:0'\n"
        "    print(f'{owner} {mode}')\n"
        "    sys.exit(0)\n"
        "os.execv('/usr/bin/stat', ['/usr/bin/stat', *sys.argv[1:]])\n"
    )
    # Fake ssh wrapper placed in bindir.
    (bindir / "ssh").write_text(E2E_SSH)
    for f in bindir.iterdir():
        if not f.is_symlink():
            f.chmod(0o755)


class InstallEndToEndTests(unittest.TestCase):
    """End-to-end simulated install runs exercising real remote shell logic."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.addCleanup(self._td.cleanup)

        # Build simulated device root filesystem.
        self.sim = self.td / "sim"
        for rel in (
            "usr/local/bin", "etc/apk/keys", "data/misc/echolocal",
            "data/techo5-linux", "run/techo5", "proc/100",
        ):
            (self.sim / rel).mkdir(parents=True, exist_ok=True)
        self.stock_echod = b"STOCK-ECHOD-BINARY\n"
        self.stock_inittab = b"::respawn:/usr/local/bin/techo5-run\n"
        self.stock_state = {
            "brain": {"provider": "old"},
            "wake": {"engine": "old"},
            "alarms": [{"id": "a1", "enabled": True, "label": "Morning"}],
            "timers": [],
            "custom_setting": {"volume_floor": 12},
        }
        (self.sim / "usr/local/bin/echod").write_bytes(self.stock_echod)
        (self.sim / "usr/local/bin/echod").chmod(0o755)
        (self.sim / "etc/inittab").write_bytes(self.stock_inittab)
        (self.sim / "data/misc/echolocal/state.json").write_text(json.dumps(self.stock_state))
        (self.sim / "etc/apk/keys/test.pub").write_text("key")
        (self.sim / "etc/resolv.conf").write_text("nameserver 1.1.1.1\n")
        (self.sim / "etc/passwd").write_text("root:x:0:0:root:/root:/bin/sh\n")
        (self.sim / "etc/group").write_text("root:x:0:\n")
        (self.sim / "run/techo5/ntp-set").write_text("")
        (self.sim / "proc/mounts").write_text("")
        (self.sim / "proc/100/exe").symlink_to(self.sim / "usr/local/bin/echod")
        (self.sim / "echod.running").write_text("")
        make_e2e_mocks(self.sim)

        # Build isolated repo copy containing real configure.py, define.py, rollback-stock.sh.
        self.repo = self.td / "repo"
        self.repo.mkdir()
        shutil.copytree(REPO / "standalone", self.repo / "standalone")
        shutil.copytree(REPO / "controls", self.repo / "controls")
        shutil.copy(REPO / "voice.py", self.repo / "voice.py")
        (self.repo / "duplex").mkdir()

        # Create minimal fake pinned SDK checkout.
        sdk = self.repo / "local/sdk"
        (sdk / "linux/src/musegadget").mkdir(parents=True)
        (sdk / "linux/src/musegadget/__init__.py").write_text("# sdk stub\n")
        git_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.td),
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
        }
        subprocess.run(["git", "-C", str(sdk), "init", "-q"], check=True, env=git_env)
        subprocess.run(["git", "-C", str(sdk), "add", "."], check=True, env=git_env)
        subprocess.run(["git", "-C", str(sdk), "commit", "-qm", "stub"], check=True, env=git_env)
        pin = subprocess.check_output(["git", "-C", str(sdk), "rev-parse", "HEAD"], text=True, env=git_env).strip()

        # Copy install.sh with SDK_PIN pointed at our local stub repo only.
        inst = INSTALL.read_text().replace(
            'SDK_PIN="04ecfc85d6fa0ace66248d7dc781fc690ac39f21"',
            f'SDK_PIN="{pin}"',
            1,
        )
        (self.repo / "install.sh").write_text(inst)
        (self.repo / "install.sh").chmod(0o755)

        # Fake prebuilt artifacts.
        (self.repo / "local/ww/arm").mkdir(parents=True)
        (self.repo / "local/ww/echod").write_bytes(b"STANDALONE-ECHOD-BINARY\n")
        (self.repo / "local/ww/echod-duplex").write_bytes(b"DUPLEX-ECHOD-BINARY\n")
        (self.repo / "local/ww/arm/hey-muse").write_bytes(b"HEY-MUSE-BINARY\n")

        # Fake standalone/run (implements `check`).
        (self.repo / "standalone/run").write_text("#!/bin/sh\necho 'run check OK'\nexit 0\n")
        (self.repo / "standalone/run").chmod(0o755)
        # Fake standalone/provision.sh (records invocation).
        (self.repo / "standalone/provision.sh").write_text(
            "#!/bin/sh\necho provisioned >>\"$SIM_ROOT/.provisioned\"\nexit 0\n"
        )
        (self.repo / "standalone/provision.sh").chmod(0o755)

        # Fake duplex/install.sh (simulates switching on-flash echod to echod-duplex and creating duplex.sock).
        (self.repo / "duplex/install.sh").write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, shutil, socket, sys\n"
            "from pathlib import Path\n"
            "if os.environ.get('SIM_DUPLEX_FAIL'):\n"
            "    sys.stderr.write('SIMULATED: duplex install failed\\n')\n"
            "    sys.exit(1)\n"
            "sim = Path(os.environ['SIM_ROOT'])\n"
            "repo = Path(__file__).resolve().parents[1]\n"
            "shutil.copy2(repo / 'local/ww/echod-duplex', sim / 'usr/local/bin/echod')\n"
            "(sim / 'usr/local/bin/echod').chmod(0o755)\n"
            "(sim / 'proc/100/exe').unlink(missing_ok=True)\n"
            "(sim / 'proc/100/exe').symlink_to(sim / 'usr/local/bin/echod')\n"
            "(sim / 'data/rootdot/muse/duplex.enabled').write_text('')\n"
            "(sim / 'run/muse-duplex.enabled').write_text('')\n"
            "if not os.environ.get('SIM_STALE_WAKE'):\n"
            "    with (sim / 'data/techo5-linux/echod.log').open('a') as f: print('wake word ready id=hey_muse', file=f)\n"
            "sock_p = sim / 'data/rootdot/muse/root/run/musegadget/duplex.sock'\n"
            "sock_p.parent.mkdir(parents=True, exist_ok=True)\n"
            "if not sock_p.exists():\n"
            "    s = socket.socket(socket.AF_UNIX); s.bind(str(sock_p)); s.close()\n"
            "if os.environ.get('SIM_CREATE_FULL_DUPLEX_FLAG'):\n"
            "    f = sim / 'data/rootdot/muse/root/etc/muse-full-duplex.enabled'\n"
            "    f.parent.mkdir(parents=True, exist_ok=True); f.write_text('')\n"
            "# Drop mock dot_runtime + muse_name Unix socket responder for final verification.\n"
            "sp = sim / 'data/rootdot/muse/root/usr/lib/python3.14/site-packages'\n"
            "sp.mkdir(parents=True, exist_ok=True)\n"
            "cv = 'False' if os.environ.get('SIM_CLOCK_INVALID') else 'True'\n"
            "(sp / 'dot_runtime.py').write_text(\n"
            "    'def drop_privileges(): pass\\n'\n"
            "    'class _C:\\n'\n"
            "    f'    def run(self, n, a): return {{\"ok\": True, \"payload\": {{\"clock_valid\": {cv}}}}}\\n'\n"
            "    'def controls(): return _C()\\n'\n"
            ")\n"
            "ms = sim / 'data/rootdot/muse/root/run/musegadget/musegadget.sock'\n"
            "ms.unlink(missing_ok=True)\n"
            "import threading\n"
            "srv = socket.socket(socket.AF_UNIX); srv.bind(str(ms)); srv.listen(1)\n"
            "# Fork a tiny detached responder that answers one muse_name query.\n"
            "pid = os.fork()\n"
            "if pid == 0:\n"
            "    os.setsid()\n"
            "    devnull = os.open(os.devnull, os.O_RDWR)\n"
            "    for fd in (0, 1, 2): os.dup2(devnull, fd)\n"
            "    os.close(devnull)\n"
            "    try:\n"
            "        srv.settimeout(15)\n"
            "        conn, _ = srv.accept()\n"
            "        conn.recv(1024)\n"
            "        name = '' if os.environ.get('SIM_NO_MUSE_NAME') else 'test-dot'\n"
            "        conn.sendall((f'{{\"ok\": true, \"muse_name\": \"{name}\"}}\\n').encode())\n"
            "        conn.close()\n"
            "    except OSError:\n"
            "        pass\n"
            "    finally:\n"
            "        srv.close(); os._exit(0)\n"
            "srv.close()\n"
            "sys.exit(0)\n"
        )
        (self.repo / "duplex/install.sh").chmod(0o755)
        self.pair = make_pair_dir(self.td)

    def run_e2e(self, extra_args=None, extra_env=None):
        env = {
            "PATH": f"{self.sim}/bin:/usr/bin:/bin",
            "HOME": str(self.td),
            "SIM_ROOT": str(self.sim),
            "SIM_OWNER_DB": str(self.sim / ".owner.json"),
            "LC_ALL": "C",
        }
        if extra_env:
            env.update(extra_env)
        args = ["root@dot.local", "--pair-dir", str(self.pair), *(extra_args or [])]
        return subprocess.run(
            [BASH, str(self.repo / "install.sh"), *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, cwd=self.repo, timeout=30,
        )

    def test_e2e_fresh_install_success_ownership_and_half_duplex(self):
        r = self.run_e2e()
        self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
        self.assertIn("VERIFY_ALL_OK mode=half-duplex", r.stdout)
        self.assertIn("Muse Dot installed on root@dot.local", r.stdout)
        # Staging directories and tx marker cleaned up.
        self.assertFalse((self.sim / "data/rootdot/stage").exists())
        self.assertFalse((self.sim / "data/rootdot/config").exists())
        self.assertFalse((self.sim / "data/rootdot/.muse-install-tx").exists())
        # Half-duplex default: full-duplex opt-in flag must NOT exist.
        self.assertFalse((self.sim / "data/rootdot/muse/root/etc/muse-full-duplex.enabled").exists())
        # Verify explicit ownership normalization over non-root tar extraction.
        owners = json.loads((self.sim / ".owner.json").read_text())
        self.assertEqual(owners["data/rootdot/device.json"], "0:0")
        self.assertEqual(owners["data/rootdot/device.token"], "0:0")
        self.assertEqual(owners["data/rootdot/muse/root/etc/voice.key"], "23170:23170")
        for f in ("identity.json", "pairing.json", "sdk_token"):
            self.assertEqual(owners[f"data/rootdot/muse/root/var/lib/musegadget/{f}"], "23170:23170")
        self.assertEqual(owners["data/rootdot/muse/root/etc/muse-ca.pem"], "0:0")
        self.assertEqual(owners["usr/local/bin/echod"], "0:0")
        self.assertEqual(owners["usr/local/bin/hey-muse"], "0:0")
        self.assertEqual(owners["data/misc/echolocal/state.json"], "0:0")
        # Permissions.
        self.assertEqual((self.sim / "data/rootdot/device.token").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.sim / "data/rootdot/muse/root/etc/voice.key").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.sim / "data/rootdot/muse/root/etc/muse-ca.pem").stat().st_mode & 0o777, 0o644)
        self.assertEqual((self.sim / "usr/local/bin/echod").stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.sim / "data/rootdot/backup/rollback-stock.sh").stat().st_mode & 0o777, 0o700)
        # Schedules and unrelated settings preserved.
        final_state = json.loads((self.sim / "data/misc/echolocal/state.json").read_text())
        self.assertEqual(final_state["alarms"], self.stock_state["alarms"])
        self.assertEqual(final_state["custom_setting"], self.stock_state["custom_setting"])

    def test_e2e_existing_rootdot_refused(self):
        (self.sim / "data/rootdot").mkdir(parents=True)
        (self.sim / "data/rootdot/keep.txt").write_text("user-data")
        r = self.run_e2e()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("/data/rootdot already exists", r.stderr)
        self.assertEqual((self.sim / "data/rootdot/keep.txt").read_text(), "user-data")

    def test_e2e_concurrent_claim_refused_without_deleting_existing(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "concurrent_claim"})
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((self.sim / "data/rootdot/keep.txt").read_text(), "do-not-delete")

    def test_e2e_mismatch_tx_marker_refuses_cleanup(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "mismatch_tx"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("transaction marker mismatch", r.stderr)
        self.assertTrue((self.sim / "data/rootdot").exists())

    def test_e2e_insufficient_storage_refused(self):
        r = self.run_e2e(extra_env={"SIM_LOW_DISK": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("insufficient free space", r.stderr)
        self.assertFalse((self.sim / "data/rootdot").exists())

    def test_e2e_interrupted_transfer_cleans_up_and_is_retryable(self):
        r1 = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "transfer"})
        self.assertNotEqual(r1.returncode, 0)
        self.assertIn("removed transaction-owned", r1.stderr + r1.stdout)
        self.assertFalse((self.sim / "data/rootdot").exists())
        # Retry succeeds cleanly.
        r2 = self.run_e2e()
        self.assertEqual(r2.returncode, 0, r2.stdout + "\n" + r2.stderr)

    def test_e2e_alpine_failure_cleans_up(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "alpine"})
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.sim / "data/rootdot").exists())
        self.assertEqual((self.sim / "usr/local/bin/echod").read_bytes(), self.stock_echod)

    def test_e2e_post_stop_failure_resumes_unmodified_stock(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "post_stop"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SIMULATED_POST_STOP_FAIL", r.stderr)
        self.assertTrue((self.sim / "echod.running").exists())
        self.assertEqual((self.sim / "usr/local/bin/echod").read_bytes(), self.stock_echod)
        self.assertFalse((self.sim / "run/techo5/hold").exists())
        self.assertFalse((self.sim / "data/rootdot").exists())

    def test_publication_failure_keeps_late_state_and_resumes_stock(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "manifest_gap"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SIMULATED_PUBLISH_FAIL", r.stderr)
        self.assertNotIn("automatic stock rollback failed", r.stderr)
        self.assertIn("late-alarm", (self.sim / "data/misc/echolocal/state.json").read_text())
        self.assertFalse((self.sim / "run/techo5/hold").exists())
        self.assertTrue((self.sim / "echod.running").exists())
        self.assertFalse((self.sim / "data/rootdot").exists())

    def test_late_external_hold_survives(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "late_hold"})
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("restoring stock", r.stderr)
        self.assertEqual((self.sim / "run/techo5/hold").read_text(), "external")
        self.assertTrue((self.sim / "echod.running").exists())

    def test_rechecks_native_timer_just_before_cutover(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "late_timer"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("timer is due", r.stderr)
        self.assertTrue((self.sim / "echod.running").exists())
        self.assertFalse((self.sim / "data/rootdot").exists())

    def test_e2e_configure_failure_auto_rolls_back(self):
        (self.repo / "standalone/configure.py").write_text("raise SystemExit('bad config')\n")
        r = self.run_e2e()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("restoring stock TECHO5", r.stderr)
        self.assertEqual((self.sim / "usr/local/bin/echod").read_bytes(), self.stock_echod)
        self.assertFalse((self.sim / "run/techo5/hold").exists())

    def test_e2e_service_startup_failure_auto_rolls_back(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "startup"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("link/voice did not become healthy", r.stderr)
        self.assertEqual((self.sim / "usr/local/bin/echod").read_bytes(), self.stock_echod)
        self.assertFalse((self.sim / "run/techo5/hold").exists())

    def test_e2e_duplex_step_failure_leaves_standalone_healthy(self):
        r = self.run_e2e(extra_env={"SIM_DUPLEX_FAIL": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("left on standalone Muse Dot", r.stderr)
        self.assertNotIn("restoring stock TECHO5", r.stderr)
        self.assertEqual((self.sim / "usr/local/bin/echod").read_bytes(), b"STANDALONE-ECHOD-BINARY\n")
        self.assertTrue((self.sim / "data/rootdot/muse/enabled").exists())

    def test_e2e_late_schedule_before_stop_is_preserved(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "late_schedule"})
        self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
        final_state = json.loads((self.sim / "data/misc/echolocal/state.json").read_text())
        ids = [a["id"] for a in final_state["alarms"]]
        self.assertIn("late-alarm", ids)
        self.assertEqual(final_state["custom_setting"], self.stock_state["custom_setting"])

    def test_e2e_external_hold_refused_without_stock_rollback(self):
        r = self.run_e2e(extra_env={"SIM_FAIL_PHASE": "external_hold"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("/run/techo5/hold already present", r.stderr)
        self.assertNotIn("restoring stock TECHO5", r.stderr)
        # External hold was NOT removed by rollback!
        self.assertTrue((self.sim / "run/techo5/hold").exists())

    def test_e2e_verify_rejects_unexpected_full_duplex_flag(self):
        r = self.run_e2e(extra_env={"SIM_CREATE_FULL_DUPLEX_FLAG": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("expected half-duplex default", r.stderr)
        self.assertNotIn("Muse Dot installed on", r.stdout)

    def test_e2e_verify_rejects_missing_muse_registration(self):
        r = self.run_e2e(extra_env={"SIM_NO_MUSE_NAME": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Muse registration check failed", r.stderr)
        self.assertNotIn("Muse Dot installed on", r.stdout)

    def test_standalone_wake_message_does_not_prove_final_daemon_ready(self):
        r = self.run_e2e(extra_env={"SIM_STALE_WAKE": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("wake word ready line", r.stderr)
        self.assertIn("wake word ready", (self.sim / "data/techo5-linux/echod.log").read_text())

    def test_e2e_verify_rejects_invalid_clock(self):
        r = self.run_e2e(extra_env={"SIM_CLOCK_INVALID": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("clock_valid=false", r.stderr)
        self.assertNotIn("Muse Dot installed on", r.stdout)


if __name__ == "__main__":
    unittest.main()
