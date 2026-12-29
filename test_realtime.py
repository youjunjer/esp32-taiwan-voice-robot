"""Exercise the real WebSocket transport locally with synthetic samples."""
import base64
import json
import threading
import unittest

from websockets.sync.server import serve
from websockets.sync.client import connect
from realtime import PCM, answer, configure, send, speech_gain, speech_turn


class RealtimeTest(unittest.TestCase):
    def test_local_detection(self):
        class Detector:
            def is_speech(self, data, rate):
                return any(data)

        silent = bytes(640)
        voice = b"\x80\x00" * 320
        def turn(frames):
            return list(speech_turn(frames, Detector(), lambda: True))

        # Reject a short burst, retain onset, allow a pause, then end the turn.
        prefix = [voice]*3 + [silent]*50
        words = [voice]*10 + [silent]*15 + [voice]*20
        output = turn(prefix + words + [silent]*40)
        self.assertEqual(output, [silent]*11 + words + [silent]*33)
        self.assertEqual(len(turn([voice]*1100)), 1000)
        with self.assertRaises(RuntimeError):
            next(speech_turn([silent]*100, Detector(), lambda: True))

    def test_speech_gain(self):
        from array import array
        data = array("h", [0]*320 + [1000]*6400 + [32767, -32768]*161).tobytes()
        out = b"".join(speech_gain([data[:124], data[124:]]))
        self.assertEqual(out, b"".join(speech_gain([data])))
        samples = array("h", out)
        self.assertEqual(len(out), len(data))
        self.assertEqual(max(samples[:320]), 0)
        self.assertGreater(samples[6719], 1800)
        self.assertLessEqual(max(map(abs, samples)), 32000)
        self.assertGreater(samples[6720], 0)
        self.assertLess(samples[6721], 0)

    def test_two_turns(self):
        finished = threading.Event()

        def mock(ws):
            def receive(kind):
                msg = json.loads(ws.recv(timeout=3))
                self.assertEqual(msg["type"], kind)
                return msg
            send(ws, "session.created")
            session = receive("session.update")["session"]
            self.assertEqual(session["audio"]["input"], {"format": PCM, "turn_detection": None})
            self.assertEqual(session["audio"]["output"]["voice"], "marin")
            send(ws, "session.updated")
            for _ in range(2):
                data = b"".join(base64.b64decode(receive("input_audio_buffer.append")["audio"])
                                for _ in range(10))
                self.assertEqual(len(data), 9598)
                receive("input_audio_buffer.commit")
                receive("response.create")
                for block in (data[:326], data[326:]):
                    send(ws, "response.output_audio.delta", delta=base64.b64encode(block).decode())
                send(ws, "response.done", response={"status": "completed"})
            finished.set()

        with serve(mock, "127.0.0.1", 0) as server:
            port = server.socket.getsockname()[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            with connect(f"ws://127.0.0.1:{port}", proxy=None) as ws:
                configure(ws, "marin")
                for _ in range(2):
                    pcm = b"".join(answer(ws, [b"\x10\x00"*320]*10))
                    self.assertEqual(pcm, b"\x80\x00"*3199)  # linear interpolation needs one lookahead sample
                self.assertTrue(finished.wait(2))
            server.shutdown()
            thread.join(2)


if __name__ == "__main__":
    unittest.main()
