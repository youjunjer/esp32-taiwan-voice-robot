"""Exercise the real WebSocket transport locally with synthetic samples."""
import base64
import json
import threading
import unittest
from unittest.mock import Mock
from realtime import reply
from web_lookup import summarize

from websockets.sync.server import serve
from websockets.sync.client import connect
from realtime import PCM, answer, configure, send, speech_gain, speech_turn


class RealtimeTest(unittest.TestCase):
    def test_search_then_audio(self):
        ws = Mock()
        tool = {"type": "function_call", "call_id": "a", "name": "lookup_web",
                "arguments": json.dumps({"query": "Taipei weather"})}
        ws.recv.side_effect = [json.dumps(e) for e in [
            {"type": "response.done", "response": {"status": "completed", "output": [tool]}},
            {"type": "response.output_audio.delta", "delta": "AAAAAA=="},
            {"type": "response.done", "response": {"status": "completed"}},
        ]]
        search = Mock(return_value={"summary": "demo", "sources": [{"domain": "example.org"}]})
        self.assertTrue(b"".join(reply(ws, search)))
        search.assert_called_once_with("Taipei weather")
        events = [json.loads(c.args[0]) for c in ws.send.call_args_list]
        self.assertEqual(events[1]["item"]["call_id"], "a")
        self.assertEqual(events[2]["response"]["tool_choice"], "none")

    def test_require_web_sources(self):
        data = {"status": "completed", "output": [
            {"type": "web_search_call", "status": "completed"},
            {"type": "message", "content": [{"type": "output_text", "text": "demo",
                                              "annotations": []}]}
        ]}
        self.assertIn("error", summarize(data))
        data["output"][0]["action"] = {"sources": [{"url": "https://example.net/"}]}
        self.assertFalse(summarize(data)["inline_citations"])
        data["output"][1]["content"][0]["annotations"].append(
            {"type": "url_citation", "url": "https://example.org/weather"})
        self.assertEqual(summarize(data)["sources"][0]["domain"], "example.org")

    def test_local_detection(self):
        class Detector:
            def is_speech(self, data, rate):
                return any(data)

        silent = bytes(640)
        voice = b"\x80\x00" * 320
        def turn(frames):
            return list(speech_turn(frames, Detector(), lambda: True))

        # Reject a short burst, retain onset, allow a pause, then end the turn.
        prefix = [voice]*7 + [silent]*50 + [b"\x2d\x00"*320]*25 + [silent]*50
        words = [voice]*10 + [silent]*15 + [voice]*20
        on_voice = Mock()
        output = list(speech_turn(prefix + words + [silent]*40, Detector(),
                                  lambda: True, on_voice=on_voice))
        on_voice.assert_called_once_with()
        self.assertEqual(output, [silent]*6 + words + [silent]*33)
        for background in ([voice]*9, [bytes([65, 0])*320]*20):
            frames = background + [silent]*50 + words + [silent]*40
            self.assertEqual(turn(frames), [silent]*6 + words + [silent]*33)
            low = speech_turn(frames, Detector(), lambda: True, sensitivity="low")
            self.assertEqual(next(low), background[0])
        normal = speech_turn(prefix + words + [silent]*40, Detector(), lambda: True,
                             sensitivity="normal")
        self.assertEqual(next(normal), voice)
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
