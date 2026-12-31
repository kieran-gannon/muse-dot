"""One Muse voice call per utterance, inside a persistent Python process."""
import asyncio
from contextlib import asynccontextmanager
import queue
import threading

from musegadget import __version__, config, identity, muse_api, server_hosts
from musegadget.link_client import DeviceDescription, LinkSession
from musegadget.voice_call import VoiceCall, TRANSPORT_READY_TIMEOUT_S
import voice


async def frames(pcm):
    audio = voice.upsample(pcm)
    for i in range(0, len(audio), 1920):
        yield audio[i:i+1920]


class Output:
    def __init__(self):
        self.audio = bytearray()
        self.blocks = queue.Queue(maxsize=35)
        self.sent = 0
        self.closed = threading.Event()
        self.timer = None

    def write(self, data):
        if self.closed.is_set():
            raise BrokenPipeError
        if self.timer:
            self.timer.cancel()
        self.audio.extend(data)
        # TECHO5 permits 32 chunks, with a 650 ms initial cushion.
        threshold = 48000 if not self.sent else 38400 if self.sent < 16 else 86400
        if self.sent < 31 and len(self.audio) >= threshold:
            self.send()
        elif self.sent < 31:
            # Deliver the last short packet before the SDK's idle timeout.
            self.timer = asyncio.get_running_loop().call_later(0.15, self.send)

    def send(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.audio and (self.sent or any(self.audio)):
            self.blocks.put_nowait(bytes(self.audio))
            self.sent += 1
        self.audio.clear()

    def flush(self):
        # SDK flushes on normal shutdown too. PCM accepted by write is
        # committed, as with WavAudio, including the last incomplete packet.
        pass


@asynccontextmanager
async def connected():
    state, pair = config.pairing_state()
    if state != config.VALID:
        raise ValueError("pairing")
    node = identity.load_or_create().paired_node_id(pair)
    if not node:
        raise ValueError("pairing")
    owner = config.pairing_owner(pair)
    leases, status = await asyncio.wait_for(asyncio.to_thread(
        muse_api.fetch_vms_with_status, pair["access_token"],
        muse_api.api_root(pair.get("api_url_v2", ""))), muse_api.FETCH_TIMEOUT_S)
    if status != 200 or len(leases) != 1:
        raise ValueError("vm lookup")
    vm = leases[0]
    session = LinkSession(
        noise_host=server_hosts.noise_host(pair.get("noise_host")),
        vm_id=muse_api.vm_session_id(vm), vm_auth_token=vm["vm_auth_token"],
        app_id="hatch-web", register_device=False,
        device=DeviceDescription(node, "Muse voice", __version__, {}),
        run_command=lambda *a: {"ok": False, "error": "voice only"},
        owner_guard=lambda: config.pairing_is(owner))
    stop = asyncio.Event()
    link = asyncio.create_task(session.run(stop))
    try:
        await session.wait_transport_ready(TRANSPORT_READY_TIMEOUT_S)
        yield session, node
    finally:
        stop.set()
        if not link.done():
            await asyncio.wait({link}, timeout=3)
        link.cancel()
        await asyncio.gather(link, return_exceptions=True)


async def conversation(pcm, output):
    async with connected() as (session, node):
        call = VoiceCall(session, device_id=node, idle_timeout=4, overall_timeout=55)
        await call.run(frames(pcm), output)
        output.send()


def stream(pcm):
    output = Output()

    def worker():
        try:
            asyncio.run(conversation(pcm, output))
        except Exception as exc:
            print("Voice exception:", type(exc).__name__, flush=True)
            output.blocks.put_nowait(ValueError("call failed"))
        finally:
            output.blocks.put_nowait(None)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        while True:
            block = output.blocks.get(timeout=75)
            if block is None:
                if not output.sent:
                    raise ValueError("no audio")
                break
            if isinstance(block, Exception):
                raise block
            yield block
    finally:
        output.closed.set()
        thread.join(timeout=3)


def serve(key):
    if len(key) < 32:
        raise RuntimeError("Missing voice key")
    with voice.Server(("127.0.0.1", 8792), voice.Voice) as server:
        server.dot = "127.0.0.1"
        server.auth = b"Bearer " + key
        server.source = stream
        server.serve_forever()
