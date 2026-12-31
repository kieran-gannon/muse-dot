"""Forward one post-wake TECHO5 turn to a native Muse audio call."""
import array
import base64
import hmac
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer

from musegadget import config, muse_api


def single_vm():
    state, pair = config.pairing_state()
    if state != config.VALID:
        raise ValueError("pairing")
    vms, status = muse_api.fetch_vms_with_status(
        pair["access_token"], muse_api.api_root(pair.get("api_url_v2", "")))
    if status != 200 or len(vms) != 1:
        raise ValueError("vm lookup")
    return muse_api.vm_session_id(vms[0])


def upsample(pcm):
    # Each pair of 16 kHz samples spans three 24 kHz output intervals.
    samples = array.array("h", pcm)
    samples.extend([samples[-1]] * 2)
    output = array.array("h")
    for i in range(0, len(samples) - 2, 2):
        a, b, c = samples[i:i+3]
        output.extend((a, (a + 2*b)//3, (2*b + c)//3))
    return output.tobytes()


def chunks(dst, process):
    """Read the SDK's growing PCM WAV without trusting its unfinished size field."""
    deadline = time.monotonic() + 67
    offset = 44
    frames = 0
    last_size = 0
    changed = time.monotonic()
    while True:
        status = process.poll()
        if status is not None and status != 0:
            raise ValueError("call failed")
        now = time.monotonic()
        if now > deadline:
            raise TimeoutError
        size = dst.stat().st_size if dst.exists() else 0
        if size != last_size:
            last_size, changed = size, now
        if size > 44 + 56 * 48000:
            raise ValueError("unexpected format")
        if status is not None and size <= 44:
            raise ValueError("no audio")
        available = size - offset
        # TECHO5 accepts at most 32 audio frames. Start with a small playback
        # cushion, reserve a frame for the tail, and grow chunks on long turns.
        target = (48000 if frames == 0 else 38400 if frames < 16 else 86400)
        stalled = now - changed > 0.25
        ready = available >= target or (stalled and available >= 6)
        if available > 0 and (status is not None or (frames < 31 and ready)):
            length = available if status is not None else available - available % 6
            if length % 2:
                raise ValueError("unexpected format")
            with dst.open("rb") as f:
                if frames == 0:
                    with wave.open(f, "rb") as w:
                        if (w.getnchannels(), w.getsampwidth(), w.getframerate(),
                                w.getcomptype(), f.tell()) != (1, 2, 24000, "NONE", 44):
                            raise ValueError("unexpected format")
                f.seek(offset)
                block = f.read(length)
            if len(block) != length:
                raise ValueError("unexpected format")
            offset += length
            if frames or any(block):
                frames += 1
                yield block
        if status is not None:
            if not frames:
                raise ValueError("no audio")
            return
        time.sleep(0.02)


def call(pcm):
    vm = single_vm()
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        src, dst = Path(tmp)/"question.wav", Path(tmp)/"reply.wav"
        with wave.open(str(src), "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", ""))
            w.writeframes(upsample(pcm))
        args = [
            "/opt/musegadget/venv/bin/musegadget", "voice-call", "--vm-id", vm,
            "--in-wav", str(src), "--out-wav", str(dst),
            "--idle-timeout", "4", "--overall-timeout", "55"
        ]
        with subprocess.Popen(args, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as process:
            try:
                yield from chunks(dst, process)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        process.kill()


def frame(kind, **fields):
    return json.dumps(dict(version=1, device_id="rootdot", status="ok",
                           type=kind, **fields)).encode() + b"\n"


class Voice(BaseHTTPRequestHandler):
    timeout = 6

    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/voice" or not hmac.compare_digest(
                self.headers.get("Authorization", "").encode(), self.server.auth):
            return self.send_error(403)
        size = self.headers.get("Content-Length", "")
        if (not size.isdecimal() or len(size) > 7 or not 1600 <= int(size) <= 1920000
                or int(size) % 2 or "Transfer-Encoding" in self.headers):
            return self.send_error(400)
        pcm = self.rfile.read(int(size))
        if len(pcm) != int(size):
            return self.send_error(400)
        started = False
        try:
            with closing(getattr(self.server, "source", call)(pcm)) as blocks:
                if "application/x-ndjson" in self.headers.get("Accept", ""):
                    for block in blocks:
                        if not started:
                            started = True
                            self.send_response(200)
                            self.send_header("Content-Type", "application/x-ndjson")
                            self.send_header("Connection", "close")
                            self.end_headers()
                            self.wfile.write(frame("meta"))
                        self.wfile.write(frame("audio", rate=24000,
                                               audio=base64.b64encode(block).decode()))
                        self.wfile.flush()
                    self.wfile.write(frame("end"))
                    return
                audio = b"".join(blocks)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:
            if started:
                # Missing end frame signals failure. Never retry a spoken action.
                self.close_connection = True
                return
            reason = str(e) if type(e) is ValueError and str(e) in (
                "pairing", "vm lookup", "call failed", "no audio", "unexpected format"
            ) else type(e).__name__
            return self.send_error(502, reason)
        body = json.dumps(dict(version=1, device_id="rootdot", status="ok",
                               rate=24000, audio=base64.b64encode(audio).decode())).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(HTTPServer):
    def verify_request(self, request, address):
        return address[0] == self.dot


if __name__ == "__main__":
    host, dot = sys.argv[1:]
    for ip in (host, dot):
        if ipaddress.ip_address(ip) not in ipaddress.ip_network("100.64.0.0/10"):
            raise SystemExit("Use Tailscale addresses")
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    os.environ["MUSEGADGET_STATE_DIR"] = str(credentials)
    with Server((host, 8792), Voice) as server:
        server.dot = dot
        server.auth = b"Bearer " + (credentials / "key").read_bytes().strip()
        server.serve_forever()
