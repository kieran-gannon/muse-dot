import asyncio
import unittest
import dot_audio
import dot_runtime


class AudioTests(unittest.IsolatedAsyncioTestCase):
    async def test_pacing_and_tail(self):
        sink = dot_audio.Output()
        frame = b"\x01\x00" * 960
        for _ in range(25):
            sink.write(frame)
        self.assertEqual(sink.blocks.get_nowait(), frame * 25)
        sink.write(frame)
        await asyncio.sleep(.2)
        self.assertEqual(sink.blocks.get_nowait(), frame)
        sink.flush()
        sink.send()
        self.assertTrue(sink.blocks.empty())

    async def test_long_reply_frame_cap(self):
        sink = dot_audio.Output()
        for i in range(1375):
            sink.write(b"\x01\x00" * 960)
        sink.send()
        self.assertEqual(sink.sent, 32)
        self.assertEqual(sum(len(sink.blocks.get_nowait()) for _ in range(sink.sent)),
                         55 * 48000)

    async def test_pcm(self):
        data = [part async for part in dot_audio.frames(bytes(32000))]
        self.assertEqual([len(p) for p in data], [1920] * 25)


class Controls(unittest.TestCase):
    def test_allowlist(self):
        from unittest.mock import patch
        from pathlib import Path
        with patch.dict("os.environ", MUSEGADGET_COMMANDS_DIR=str(Path("controls/commands").resolve())):
            executor = dot_runtime.controls()
            self.assertEqual(set(executor.specs()), {"dot.alarm", "dot.timer", "dot.cancel",
                                                     "dot.volume", "dot.list"})
            for name in ("system.run", "file.read", "file.write", "anything"):
                self.assertFalse(executor.run(name, {})["ok"])
