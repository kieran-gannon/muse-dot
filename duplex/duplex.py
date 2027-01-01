"""One private Unix connection per wake. Never store room audio or transcripts."""
import asyncio
import fcntl
import os
import socket
import struct
import time

if __name__ == "__main__":
    import sys
    sys.path.insert(0, "/opt/muse-duplex")
    import dot_runtime
    dot_runtime.drop_privileges()
    dot_runtime.install_bounded_logs()

from musegadget.voice_call import VoiceCall, ResponseStarted
import dot_audio
import voice

PATH = "/run/musegadget/duplex.sock"
LOCK_PATH = "/run/musegadget/duplex.lock"
FULL_DUPLEX = "/etc/muse-full-duplex.enabled"
HEADER = struct.Struct("!I")
FLUSH = 0xffffffff


class Duplex:
    # The speaker hardware and the short microphone lookback are outside the SDK.
    output_latency = .15
    input_latency = .08

    def __init__(self, writer):
        self.writer = writer
        self.queue = asyncio.Queue(maxsize=250)
        self.replies = self.flushes = 0
        self.call = None
        self.last_audio = 0

    async def capture(self, reader):
        while True:
            block = await asyncio.wait_for(reader.readexactly(1280), 2)
            self.queue.put_nowait(block)

    async def microphone(self):
        while True:
            yield voice.upsample(await self.queue.get())

    def event(self, event):
        if isinstance(event, ResponseStarted):
            self.replies += 1
            print("duplex response", self.replies, flush=True)

    def write(self, data):
        if self.writer.transport.get_write_buffer_size() > 24000:
            raise BufferError("speaker stalled")
        self.last_audio = time.monotonic()
        self.writer.write(HEADER.pack(len(data)) + data)

    def flush(self):
        # The SDK also flushes twice during teardown. Only a live interruption
        # should tell the speaker to discard audio it has already accepted.
        if self.call is not None and getattr(self.call, "reason", ""):
            return
        if self.last_audio and time.monotonic() - self.last_audio < .6:
            self.flushes += 1
            print("duplex playback flush", self.flushes, flush=True)
        self.last_audio = 0
        if not self.writer.is_closing():
            self.writer.write(HEADER.pack(FLUSH))

    async def talk(self):
        async with dot_audio.connected() as (session, node):
            # Decide once per call. Realtime input lets the SDK discard mic
            # frames during playback and its echo tail without replaying them.
            half = not os.path.isfile(FULL_DUPLEX)
            call = VoiceCall(session, device_id=node, half_duplex=half,
                             collect_mic_stats=half,
                             idle_timeout=20, overall_timeout=1800, speech_timeout=6,
                             mic_threshold=320, on_event=self.event)
            self.call = call
            print("duplex opened", "half" if half else "full", flush=True)
            try:
                reason = await call.run(self.microphone(), self, realtime_input=True)
            finally:
                if half:
                    print("half-duplex gated_ms", call.mic_stats.gated_samples // 24, flush=True)
            print("duplex ended", reason, self.replies, flush=True)
            self.writer.write(HEADER.pack(0))
            await self.writer.drain()

    async def run(self, reader):
        tasks = [asyncio.create_task(self.capture(reader)), asyncio.create_task(self.talk())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def acquire_lock(path=LOCK_PATH):
    """Ensure a second instance never unlinks an active Unix socket."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise RuntimeError("duplex already running")
    return fd


async def main():
    os.umask(0o077)
    # Keep the lock descriptor open for the lifetime of the server.
    lock_fd = acquire_lock()
    lock = asyncio.Lock()

    async def handle(reader, writer):
        try:
            peer = writer.get_extra_info("socket").getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            if struct.unpack("3i", peer)[1] != 0:
                return
            async with asyncio.timeout(1810):
                async with lock:
                    await Duplex(writer).run(reader)
        except asyncio.IncompleteReadError:
            print("duplex device disconnected", flush=True)
        except Exception as exc:
            print("duplex error", type(exc).__name__, flush=True)
        finally:
            writer.close()

    try:
        async with await asyncio.start_unix_server(handle, PATH) as server:
            print("duplex ready", flush=True)
            await server.serve_forever()
    finally:
        os.close(lock_fd)


if __name__ == "__main__":
    asyncio.run(main())
