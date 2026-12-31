"""Single-Dot text relay for a paired Muse Linux service."""
import argparse
import hmac
import ipaddress
import json
import os
import re
import socket
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CHAT = str(uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/kieran-gannon/muse-dot/side-chat"))
TAILNET = ipaddress.ip_network("100.64.0.0/10")


def ask(path, text):
    request = {"message": text, "session_id": CHAT, "wait": 30}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(35)
        sock.connect(str(path))
        sock.sendall(json.dumps(request).encode() + b"\n")
        with sock.makefile("rb") as stream:
            result = json.loads(stream.readline(65536))
    if not isinstance(result, dict) or result.get("ok") is not True or result.get("partial"):
        raise ValueError("No complete answer")
    reply = result.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        raise ValueError("Empty answer")
    reply = reply.strip()
    if len(reply.encode()) > 2400:
        reply = reply.encode()[:2300].decode(errors="ignore").rsplit(" ", 1)[0]
        reply += "… Read the rest in Muse."
    return reply


class Handler(BaseHTTPRequestHandler):
    timeout = 6

    def log_message(self, *args):
        pass  # Never log speech, tokens or request URLs.

    def do_POST(self):
        auth = self.headers.get("Authorization", "").encode()
        if self.path != "/ask" or not hmac.compare_digest(auth, self.server.auth):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 16384 or "Transfer-Encoding" in self.headers:
                raise ValueError
            obj = json.loads(self.rfile.read(size))
            if not isinstance(obj, dict) or set(obj) != {"text"}:
                raise ValueError
            text = obj["text"]
            if not isinstance(text, str) or not text.strip() or len(text.encode()) > 8000:
                raise ValueError
        except (ValueError, RecursionError):
            return self.send_error(400)
        try:
            body = json.dumps({"reply": ask(self.server.sdk, text.strip())}).encode()
        except (ValueError, OSError, RecursionError):
            return self.send_error(502)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Relay(HTTPServer):
    def verify_request(self, request, client_address):
        return client_address[0] == self.dot


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", required=True)
    parser.add_argument("--dot", required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--socket", default="/run/musegadget/musegadget.sock")
    args = parser.parse_args()
    if any(ipaddress.ip_address(ip) not in TAILNET for ip in (args.bind, args.dot)):
        parser.error("Use the two Tailscale IPv4 addresses")
    key = args.key.read_text().strip()
    # DynamicUser can receive a named read ACL from systemd. Its ACL mask
    # appears in the group bits even when the owning group has no access.
    managed = os.getenv("CREDENTIALS_DIRECTORY") == str(args.key.parent)
    if (args.key.stat().st_mode & (0o007 if managed else 0o077)
            or not re.fullmatch("[a-f0-9]{64}", key)):
        parser.error("Expected a private 32-byte hex key file")
    with Relay((args.bind, 8791), Handler) as server:
        server.dot = args.dot
        server.auth = f"Bearer {key}".encode()
        server.sdk = args.socket
        server.serve_forever()
