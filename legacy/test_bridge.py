"""Exercise the actual RootDot HTTP API and Muse SDK socket with fake cloud endpoints."""
import asyncio
import base64
import json
import subprocess
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from musegadget.service import Service
from bridge import CHAT, Handler, Relay

HOST = "127.0.0.1"
KEY = "a" * 64


class Speech(BaseHTTPRequestHandler):
    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/audio/transcriptions":
            body = b'{"text":"Ask Muse, what is two plus two?"}'
            mime = "application/json"
        elif self.path == "/audio/speech":
            self.server.said = json.loads(data)["input"]
            body = bytes(4800)
            mime = "audio/pcm"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.end_headers()
        self.wfile.write(body)


def post(port, path, data, key=KEY):
    conn = HTTPConnection(HOST, port, timeout=8)
    try:
        conn.request("POST", path, data, {"Authorization": "Bearer " + key,
                                          "X-RootDot-Turn-ID": "b" * 32})
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


class RoundTrip(unittest.IsolatedAsyncioTestCase):
    async def test_voice(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            sdk = Service.__new__(Service)
            sdk.executor = Mock()
            sdk.executor.account.gid = __import__("os").getgid()
            session = Mock()
            session.send_chat = AsyncMock(return_value={"ok": True, "reply": "Four."})
            sdk._routable = lambda: session

            async def respond(target, send, chat, wait):
                return await send()

            sdk._send_and_wait = respond
            async with await sdk.serve_local(tmp / "socket"):
                with Relay((HOST, 8791), Handler) as relay, HTTPServer((HOST, 0), Speech) as speech:
                    relay.sdk = tmp / "socket"
                    relay.auth = ("Bearer " + KEY).encode()
                    relay.dot = HOST
                    for server in (relay, speech):
                        threading.Thread(target=server.serve_forever, daemon=True).start()
                    try:
                        await self.exercise(tmp, speech, session)
                    finally:
                        for server in (relay, speech):
                            await asyncio.to_thread(server.shutdown)

    async def exercise(self, tmp, speech, session):
        status, _ = await asyncio.to_thread(post, 8791, "/ask", b'{}', "wrong")
        self.assertEqual(status, 403)
        session.send_chat.assert_not_called()
        for name, value in [("token", KEY), ("muse.conf", HOST + "\n" + KEY)]:
            (tmp / name).write_text(value)
            (tmp / name).chmod(0o600)
        config = dict(listen=HOST + ":18766", state_dir=str(tmp), allow_test_http=True,
                      voice_token_file=str(tmp / "token"), openrouter_key_file=str(tmp / "token"),
                      openrouter_url=f"http://{HOST}:{speech.server_port}")
        (tmp / "config").write_text(json.dumps(config))
        with subprocess.Popen(["local/harness/target/debug/rootdot-harness", tmp / "config"],
                              stderr=subprocess.PIPE) as process:
            try:
                line = await asyncio.to_thread(process.stderr.readline)
                self.assertIn(b"ready", line)
                status, raw = await asyncio.to_thread(post, 18766, "/v1/voice", bytes(3200))
                self.assertEqual(status, 200, raw)
                result = json.loads(raw)
                self.assertEqual(result["route"], "muse")
                self.assertEqual(base64.b64decode(result["audio"]), bytes(4800))
                self.assertEqual(speech.said, "Four.")
                session.send_chat.assert_awaited_once_with("what is two plus two?", CHAT)
                session.send_chat.return_value = {"ok": True, "reply": "unfinished", "partial": True}
                status, _ = await asyncio.to_thread(post, 8791, "/ask", b'{"text":"test"}')
                self.assertEqual(status, 502)
            finally:
                process.terminate()
