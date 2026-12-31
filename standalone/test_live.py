import asyncio
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

import live


@asynccontextmanager
async def connected():
    yield None, "local"


class Fake:
    count = 0

    def __init__(self, *args, **kwargs):
        Fake.count += 1

    async def run(self, source, output, realtime_input):
        async for frame in source:
            if any(frame):
                output.write(frame)


class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_auth_and_reuse(self):
        key = b"x"*64
        bridge = live.Bridge(key)
        Fake.count = 0
        with patch.object(live.dot_audio, "connected", connected), patch.object(live, "VoiceCall", Fake):
            async with await asyncio.start_server(bridge.handle, "127.0.0.1", 0) as server:
                port = server.sockets[0].getsockname()[1]
                for flag, token in [(0, b"z"*64), (1, key)] + [(0, key)] + [(1, key)]*4:
                    r, w = await asyncio.open_connection("127.0.0.1", port)
                    w.write(bytes([flag])+token)
                    if token != key or (flag and not Fake.count):
                        self.assertEqual(await r.read(), b"")
                    else:
                        w.write(live.SIZE.pack(1280)+b"\1"*1280+bytes(4))
                        self.assertEqual(await r.readexactly(4), live.SIZE.pack(1920))
                        self.assertEqual(await r.readexactly(1920), b"\1"*1920)
                        self.assertEqual(await r.read(), bytes(4))
                    w.close()
                    await w.wait_closed()
                self.assertEqual(Fake.count, 1)
                self.assertIsNone(bridge.current)
