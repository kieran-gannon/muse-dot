import asyncio
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

import duplex


class Output:
    def __init__(self):
        self.out = bytearray()
        self.transport = self

    def get_write_buffer_size(self):
        return 0

    def is_closing(self):
        return False

    def write(self, data):
        self.out.extend(data)

    async def drain(self):
        pass


@asynccontextmanager
async def connected():
    yield None, "test"


class DuplexTests(unittest.IsolatedAsyncioTestCase):
    async def test_overlap_and_end(self):
        reader = asyncio.StreamReader()
        writer = Output()
        owner = self

        class SDK:
            def __init__(self, session, **kw):
                owner.assertFalse(kw["half_duplex"])
                owner.assertEqual(kw["idle_timeout"], 20)

            async def run(self, mic, out, realtime_input):
                owner.assertTrue(realtime_input)
                for i in range(1, 8):
                    out.write(b"\x01\x02")
                    reader.feed_data(bytes([i])*1280)
                    frame = await anext(mic)
                    owner.assertEqual(frame, bytes([i])*1920)
                    out.flush()
                return "remote_stop"

        with patch.object(duplex, "VoiceCall", SDK), patch.object(duplex.dot_audio, "connected", connected):
            await asyncio.wait_for(duplex.Duplex(writer).run(reader), 1)
        self.assertEqual(writer.out, (b"\0\0\0\2\1\2"+b"\xff"*4)*7+bytes(4))

    async def test_disconnect_cancels_call(self):
        reader = asyncio.StreamReader()
        stopped = asyncio.Event()

        class Blocked(duplex.Duplex):
            async def talk(self):
                reader.feed_eof()
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        with self.assertRaises(asyncio.IncompleteReadError):
            await asyncio.wait_for(Blocked(Output()).run(reader), 1)
        self.assertTrue(stopped.is_set())

    async def test_shutdown_preserves_last_word(self):
        from types import SimpleNamespace
        writer = Output()
        bridge = duplex.Duplex(writer)
        bridge.call = SimpleNamespace(reason="")
        bridge.write(b"\x01\x02")
        bridge.flush()
        self.assertTrue(writer.out.endswith(b"\xff"*4))
        for end in ("remote_stop", "remote_end", "idle_timeout"):
            bridge.call.reason = end
            bridge.write(b"\x03\x04")
            before = bytes(writer.out)
            bridge.flush()
            bridge.flush()
            self.assertEqual(writer.out, before)

    def test_single_instance_lock(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = str(Path(tmp) / "duplex.lock")
            fd = duplex.acquire_lock(lock_path)
            try:
                with self.assertRaises(RuntimeError):
                    duplex.acquire_lock(lock_path)
            finally:
                duplex.os.close(fd)
            fd2 = duplex.acquire_lock(lock_path)
            duplex.os.close(fd2)
