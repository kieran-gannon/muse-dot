"""Experimental half-duplex Muse bridge. One authenticated socket per TECHO5 turn."""
import asyncio
import hmac
import struct
import time
from pathlib import Path

from musegadget.voice_call import VoiceCall, Working, ResponseDone, ResponseStarted
if __name__ == "__main__":
    import sys
    sys.path.insert(0, "/opt/muse-live")
    import dot_runtime
    dot_runtime.drop_privileges()

import dot_audio
import voice

SIZE = struct.Struct("!I")
FRAME = 1280  # 40 ms at 16 kHz
IDLE = 15
MAX_TURNS = 5


class Call:
    def __init__(self):
        self.audio = asyncio.Queue(maxsize=375)
        self.turn = 0
        self.writer = None
        self.working = self.responding = False
        self.last = self.first = self.ended = 0
        self.task = asyncio.create_task(self.run())

    async def microphone(self):
        while True:
            try:
                data = await asyncio.wait_for(self.audio.get(), .04)
            except asyncio.TimeoutError:
                yield bytes(1920)
            else:
                yield voice.upsample(data)

    def event(self, e):
        if isinstance(e, Working):
            self.working = e.working
        elif isinstance(e, ResponseStarted):
            self.responding = True
        elif isinstance(e, ResponseDone):
            self.responding = False

    def write(self, data):
        if not self.writer:
            if any(data):
                raise RuntimeError("late output")
            return
        if not self.first and not any(data):
            return
        self.last = time.monotonic()
        if not self.first:
            self.first = self.last
        if self.writer.transport.get_write_buffer_size() > 240000:
            raise BufferError("slow playback")
        self.writer.write(SIZE.pack(len(data)) + data)

    def flush(self):
        # Only half-duplex. Already delivered samples belong to TECHO5.
        pass

    async def run(self):
        async with dot_audio.connected() as (session, node):
            call = VoiceCall(session, device_id=node, half_duplex=True,
                             idle_timeout=IDLE, overall_timeout=300,
                             collect_mic_stats=True, on_event=self.event)
            print("live call opened", flush=True)
            reason = await call.run(self.microphone(), self, realtime_input=True)
            print("live call ended", reason, self.turn, flush=True)

    async def close(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def exchange(self, reader, writer):
        self.turn += 1
        self.first = self.last = 0
        self.writer = writer
        buf = bytearray()
        total = 0
        while True:
            n, = SIZE.unpack(await reader.readexactly(4))
            if n == 0:
                break
            total += n
            if n % 2 or n > 64000 or total > 1920000 or self.task.done():
                raise ValueError("bad input")
            buf.extend(await reader.readexactly(n))
            while len(buf) >= FRAME:
                self.audio.put_nowait(bytes(buf[:FRAME]))
                del buf[:FRAME]
        self.ended = time.monotonic()
        if buf:
            self.audio.put_nowait(bytes(buf).ljust(FRAME, b"\0"))
        while not self.task.done():
            if reader.at_eof():
                raise ConnectionError("turn cancelled")
            if (self.first and not self.working and not self.responding
                    and time.monotonic() - self.last >= .65 and self.audio.empty()):
                break
            await asyncio.sleep(.04)
        if self.task.done():
            self.task.result()
        if not self.first:
            raise ValueError("no reply")
        print("live turn", self.turn, "first_audio_ms", round(1000*(self.first-self.ended)), flush=True)
        self.writer = None
        writer.write(SIZE.pack(0))
        await writer.drain()


class Bridge:
    def __init__(self, key):
        if len(key) < 32:
            raise ValueError("missing key")
        self.key = key
        self.current = None
        self.lock = asyncio.Lock()

    async def stop(self):
        if self.current:
            await self.current.close()
            self.current = None

    async def handle(self, reader, writer):
        try:
            header = await asyncio.wait_for(reader.readexactly(len(self.key)+1), 2)
            if not hmac.compare_digest(header[1:], self.key) or header[0] > 1:
                return
            async with self.lock:
                try:
                    if header[0] == 0:
                        await self.stop()
                        self.current = Call()
                    elif not self.current or self.current.task.done():
                        await self.stop()
                        return
                    await asyncio.wait_for(self.current.exchange(reader, writer), 85)
                    if self.current.turn >= MAX_TURNS:
                        await self.stop()
                except BaseException:
                    await self.stop()
                    raise
        except Exception as exc:
            print("live error", type(exc).__name__, flush=True)
        finally:
            writer.close()


async def main():
    bridge = Bridge(Path("/etc/voice.key").read_bytes().strip())
    server = await asyncio.start_server(bridge.handle, "127.0.0.1", 8793)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
