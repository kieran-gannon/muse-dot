"""Run inside the Dot's private Alpine root. No host shell or file tools."""
import os
import stat
import sys
import threading
import time
from pathlib import Path


class BoundedLogWriter:
    """In-process bounded writer keeping append-only /run logs under max_bytes.

    Zero extra processes or background threads. When a write would push the log
    past max_bytes, truncates in place and retains a short tail of recent output.
    """

    def __init__(self, fd, max_bytes, tail_bytes=None):
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.fd = fd
        self.max_bytes = max_bytes
        self.tail_bytes = min(32768, max_bytes // 4) if tail_bytes is None else min(tail_bytes, max_bytes // 2)
        self.lock = threading.Lock()
        self.tail = bytearray()
        self.truncations = 0
        self.dropped = 0
        self.disabled = False
        self.encoding = "utf-8"
        self.errors = "replace"
        try:
            self.size = os.fstat(fd).st_size
        except OSError:
            self.size = 0

    def _write_all(self, data):
        view = memoryview(data)
        while view:
            written = os.write(self.fd, view)
            if written <= 0:
                break
            view = view[written:]

    def write(self, text):
        if not text:
            return 0
        data = text.encode(self.encoding, self.errors) if isinstance(text, str) else bytes(text)
        with self.lock:
            if self.disabled:
                self.dropped += len(data)
                return len(text)
            if self.tail_bytes > 0:
                self.tail.extend(data[-self.tail_bytes:])
                if len(self.tail) > self.tail_bytes:
                    del self.tail[:-self.tail_bytes]
            try:
                if self.size + len(data) > self.max_bytes:
                    self.truncations += 1
                    self.dropped += self.size
                    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    marker = (
                        f"[muse-log] truncated at {ts} "
                        f"(cap={self.max_bytes}, count={self.truncations}, dropped={self.dropped})\n"
                    ).encode("ascii")
                    keep = max(0, self.max_bytes - len(marker))
                    tail = bytes(self.tail[-keep:]) if keep else b""
                    payload = marker + tail
                    os.ftruncate(self.fd, 0)
                    os.lseek(self.fd, 0, os.SEEK_SET)
                    self._write_all(payload)
                    self.size = len(payload)
                else:
                    self._write_all(data)
                    self.size += len(data)
            except OSError:
                self.disabled = True
                self.dropped += len(data)
        return len(text)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        pass

    def isatty(self):
        return False

    def writable(self):
        return True

    def fileno(self):
        return self.fd


def install_bounded_logs(env=None):
    """Wrap stdout/stderr when MUSE_LOG_MAX_BYTES is set and fd 1 is a regular file."""
    environ = os.environ if env is None else env
    raw = (environ.get("MUSE_LOG_MAX_BYTES") or "").strip()
    if not raw.isascii() or not raw.isdigit():
        return None
    limit = int(raw)
    if limit <= 0:
        return None
    try:
        st = os.fstat(1)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    writer = BoundedLogWriter(1, limit)
    sys.stdout = writer
    sys.stderr = writer
    return writer


def drop_privileges():
    os.umask(0o077)
    os.setgroups([3003])  # Android kernel inet group
    os.setgid(23170)
    os.setuid(23170)
    os.chdir("/var/lib/musegadget")


def controls():
    from musegadget import commands, config
    from musegadget.executor import Account, Executor, error

    class DotOnly(Executor):
        def specs(self, **kwargs):
            registered = super().specs(**kwargs)
            return {name: registered[name] for name in self.drop_ins}

        def run(self, command, params, timeout_ms=None, **kwargs):
            if command not in self.drop_ins:
                return error("Only local Dot controls are available")
            return super().run(command, params, timeout_ms, **kwargs)

    allowed = {"dot.alarm", "dot.cancel", "dot.timer", "dot.volume", "dot.list"}
    tools = commands.load(config.commands_dir())
    if {tool.name for tool in tools} != allowed:
        raise RuntimeError("Dot command definitions incomplete")
    return DotOnly(Account.current(), tools)


def main(mode):
    drop_privileges()
    if mode != "check":
        install_bounded_logs()
    import logging
    from musegadget import config, identity, tls
    from musegadget.service import run_service
    import dot_audio
    logging.basicConfig(level=logging.ERROR)
    tls.client_context()
    if mode == "check":
        import socket
        socket.getaddrinfo("gadgets.muse.ai", 443)
        executor = controls()
        assert len(executor.specs()) == 5
        assert not executor.run("system.run", {})["ok"]
        result = executor.run("dot.list", {})
        if not result["ok"]:
            raise RuntimeError(result["error"])
        print("SDK imports, TLS, DNS, scheduler and restricted commands OK",
              result["payload"]["clock_valid"])
        return
    if mode == "voice":
        dot_audio.serve(Path("/etc/voice.key").read_bytes().strip())
    elif mode == "link":
        run_service(identity.load_or_create(), controls(), config.sdk_token())
    else:
        raise ValueError("Unknown mode")


if __name__ == "__main__":
    main(sys.argv[1])
