import array
import unittest
import wave
from unittest.mock import patch
import voice


class VoiceTests(unittest.TestCase):
    def test_resample(self):
        pcm = array.array("h", [0, 300, 600, 900]).tobytes()
        self.assertEqual(list(array.array("h", voice.upsample(pcm))),
                         [0, 200, 400, 600, 800, 900])

    @patch("voice.single_vm", return_value="test")
    @patch("voice.subprocess.Popen")
    def test_native_audio(self, run, vm):
        def fake(args, **options):
            with wave.open(args[args.index("--in-wav")+1]) as src:
                self.assertEqual(src.getframerate(), 24000)
                self.assertEqual(src.getnframes(), 24000)
            with wave.open(args[args.index("--out-wav")+1], "wb") as dst:
                dst.setparams((1, 2, 24000, 0, "NONE", ""))
                dst.writeframes(b"\x01\x00" * 2400)
            process = unittest.mock.MagicMock()
            process.__enter__.return_value.poll.return_value = 0
            return process
        run.side_effect = fake
        self.assertEqual(b"".join(voice.call(bytes(32000))), b"\x01\x00" * 2400)

    def test_stream_before_close_and_exact_tail(self):
        process = unittest.mock.Mock()
        process.poll.return_value = None
        with voice.tempfile.TemporaryDirectory() as tmp:
            path = voice.Path(tmp) / "live.wav"
            blocks = voice.chunks(path, process)
            with path.open("wb") as raw, wave.open(raw, "wb") as out:
                out.setparams((1, 2, 24000, 0, "NONE", ""))
                out.writeframesraw(b"\x01\x00" * 24001)
                raw.flush()
                self.assertEqual(next(blocks), b"\x01\x00" * 24000)
                out.writeframesraw(b"\x02\x00" * 19200)
                raw.flush()
                self.assertEqual(next(blocks), b"\x01\x00" + b"\x02\x00" * 19199)
            process.poll.return_value = 0
            self.assertEqual(list(blocks), [b"\x02\x00"])

    def test_frame_budget(self):
        process = unittest.mock.Mock()
        process.poll.return_value = None
        with voice.tempfile.TemporaryDirectory() as tmp:
            path = voice.Path(tmp) / "long.wav"
            blocks = voice.chunks(path, process)
            with path.open("wb") as raw, wave.open(raw, "wb") as out:
                out.setparams((1, 2, 24000, 0, "NONE", ""))
                data = b"\x01\x00" * 43200
                for _ in range(31):
                    out.writeframesraw(data)
                    raw.flush()
                    self.assertEqual(next(blocks), data)
                out.writeframesraw(b"\x02\x00")
            process.poll.return_value = 0
            self.assertEqual(list(blocks), [b"\x02\x00"])

    def test_http_stream(self):
        from http.client import HTTPConnection
        import threading
        release = threading.Event()

        def delayed(pcm):
            yield b"\x01\x00" * 24000
            release.wait(timeout=3)
            yield b"\x02\x00" * 8

        with voice.Server(("127.0.0.1", 0), voice.Voice) as server, patch("voice.call", delayed):
            server.dot = "127.0.0.1"
            server.auth = b"Bearer test"
            worker = threading.Thread(target=server.handle_request, daemon=True)
            worker.start()
            conn = HTTPConnection(*server.server_address, timeout=2)
            try:
                conn.request("POST", "/v1/voice", bytes(3200),
                             {"Authorization": "Bearer test", "Accept": "application/x-ndjson"})
                response = conn.getresponse()
                self.assertEqual(response.getheader("Content-Type"), "application/x-ndjson")
                self.assertEqual(voice.json.loads(response.readline())["type"], "meta")
                first = voice.json.loads(response.readline())
                self.assertEqual(len(voice.base64.b64decode(first["audio"])), 48000)
                release.set()
                self.assertEqual([voice.json.loads(line)["type"] for line in response],
                                 ["audio", "end"])
            finally:
                release.set()
                conn.close()
                worker.join(timeout=3)
