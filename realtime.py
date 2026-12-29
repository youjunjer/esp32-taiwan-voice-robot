"""ESP32-S3 USB to OpenAI Realtime. No audio or conversations are saved."""
import argparse
from array import array
from collections import deque
from contextlib import closing
import webrtcvad
import math
import audioop
import base64
import getpass
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode

import serial
import web_lookup
from dotenv import load_dotenv, set_key
from websockets.sync.client import connect
from websockets.exceptions import WebSocketException

ENV = Path(__file__).with_name(".env")
FRAME = 640
PCM = {"type": "audio/pcm", "rate": 24000}


def speech_gain(chunks):
    """Process 20 ms PCM16 frames independently of WebSocket chunk boundaries."""
    gain = 1.0
    buf = bytearray()
    for chunk in chunks:
        buf.extend(chunk)
        while len(buf) >= FRAME:
            frame = array("h", buf[:FRAME])
            del buf[:FRAME]
            rms = audioop.rms(frame, 2)
            # Don't raise the gain during pauses. Reduce it quickly on loud speech.
            target = min(2.0, max(1.0, 4800 / rms)) if rms >= 180 else 1.0
            end = gain + (target - gain) * (0.65 if target < gain else 0.1)
            for i, sample in enumerate(frame):
                value = sample * (gain + (end - gain) * (i + 1) / len(frame))
                if abs(value) > 24000:
                    peak = 24000 + 8000 * math.tanh((abs(value) - 24000) / 8000)
                    value = math.copysign(peak, value)
                frame[i] = round(value)
            gain = end
            yield frame.tobytes()
    if buf:
        yield audioop.mul(buf, 2, min(gain, 32000 / max(1, audioop.max(buf, 2))))


class StreamInterrupted(RuntimeError):
    pass


class Board:
    def __init__(self, link):
        self.link = link
        link.dtr = False
        link.rts = True
        time.sleep(.15)
        link.reset_input_buffer()
        link.rts = False
        deadline = time.monotonic() + 10
        while not link.readline().startswith(b"READY"):
            if time.monotonic() > deadline:
                raise RuntimeError("找不到 VoiceRobot，請檢查 COM 埠和韌體。")
        link.write(b"v")
        if link.readline().strip() != b"USB-VOICE-1":
            raise RuntimeError("請更新 VoiceRobot 韌體。")
        link.baudrate = 460800
        time.sleep(.12)
        self.pressed()
        self.link.write(b"Y")

    def read(self, n=1):
        data = self.link.read(n)
        if len(data) != n:
            raise StreamInterrupted("USB 傳輸逾時，請重新啟動程式。")
        return data

    def set_volume(self, level):
        self.link.write(str(level).encode("ascii"))
        if self.read() != b"K":
            raise RuntimeError("音量設定失敗，請確認韌體版本。")

    def pressed(self):
        self.link.write(b"?")
        state = self.read()
        if state not in (b"B", b"."):
            raise RuntimeError("USB 通訊異常")
        return state == b"B"

    def capture(self, fixed=False):
        self.link.write(b"F" if fixed else b"M")
        for _ in range(601):
            tag = self.read()
            if tag == b"E":
                return
            if tag != b"A":
                break
            yield self.read(FRAME)
        raise RuntimeError("錄音封包錯誤")

    def stream(self):
        self.link.write(b"S")
        count = 0
        try:
            while True:
                tag = self.read()
                if tag != b"A":
                    raise StreamInterrupted("連續收音中斷，請確認已更新韌體。")
                frame = self.read(FRAME)
                count += 1
                if count % 25 == 0:
                    self.link.write(b"H")
                yield frame
        finally:
            self.link.write(b"X")
        # The host may already have one or more microphone packets buffered.

    def drain(self):
        for _ in range(110):
            tag = self.read()
            if tag == b"E":
                return
            if tag != b"A":
                break
            self.read(FRAME)
        raise RuntimeError("無法結束收音")

    def play(self, chunks):
        pending = 0
        buf = bytearray()
        def ack():
            if self.read() != b"K":
                raise RuntimeError("播放封包錯誤")
        for chunk in chunks:
            buf.extend(chunk)
            while len(buf) >= FRAME:
                self.link.write(b"P" + buf[:FRAME])
                del buf[:FRAME]
                pending += 1
                if pending >= 4:
                    ack()
                    pending -= 1
        for _ in range(pending):
            ack()
        if buf:
            self.link.write(b"P" + buf.ljust(FRAME, b"\0"))
            ack()
        self.link.write(b"D")
        ack()


def send(ws, kind, **fields):
    ws.send(json.dumps({"type": kind, **fields}))


def event(ws):
    msg = json.loads(ws.recv(timeout=30))
    if msg["type"] == "error":
        err = msg.get("error", {})
        raise RuntimeError(f"Realtime API 錯誤 {err.get('code')} {err.get('param')}")
    return msg


def configure(ws, voice, search=True):
    if event(ws)["type"] != "session.created":
        raise RuntimeError("未收到 session.created")
    session = {
        "type": "realtime", "output_modalities": ["audio"],
        "instructions": "你是台灣的語音聊天機器人。請用自然親切的台灣國語和台灣常用詞回答，預設一到三句。聽不清楚就請對方再說一次。",
        "audio": {"input": {"format": PCM, "turn_detection": None},
                  "output": {"format": PCM, "voice": voice}},
    }
    if search:
        session["instructions"] += web_lookup.GUIDANCE
        session["tools"] = [web_lookup.TOOL]
        session["tool_choice"] = "auto"
    send(ws, "session.update", session=session)
    while event(ws)["type"] != "session.updated":
        pass


def answer(ws, frames, search=None):
    state = None
    for frame in frames:
        amplified = audioop.mul(frame, 2, 8)
        data, state = audioop.ratecv(amplified, 2, 1, 16000, 24000, state)
        send(ws, "input_audio_buffer.append", audio=base64.b64encode(data).decode())
    send(ws, "input_audio_buffer.commit")
    yield from reply(ws, search)


def reply(ws, search):
    send(ws, "response.create")
    used = False
    state = None
    heard = False
    while True:
        msg = event(ws)
        if msg["type"] == "response.output_audio.delta":
            raw = base64.b64decode(msg["delta"], validate=True)
            data, state = audioop.ratecv(raw, 2, 1, 24000, 16000, state)
            heard |= bool(data)
            yield data
        elif msg["type"] == "response.done":
            result = msg["response"]
            calls = [x for x in result.get("output", []) if x.get("type") == "function_call"]
            if calls and result["status"] == "completed" and not used:
                used = True
                for n, call in enumerate(calls):
                    output = {"error": "此輪無法再查詢"}
                    if n == 0 and search and call.get("name") == "lookup_web":
                        try:
                            query = json.loads(call["arguments"])["query"]
                        except (KeyError, ValueError, TypeError):
                            query = None
                        if isinstance(query, str) and 0 < len(query.strip()) <= 400:
                            print("正在查詢網路資料…", flush=True)
                            output = search(query.strip())
                    send(ws, "conversation.item.create", item={
                        "type": "function_call_output", "call_id": call["call_id"],
                        "output": json.dumps(output, ensure_ascii=False),
                    })
                send(ws, "response.create", response={"tool_choice": "none"})
                state = None
                heard = False
                continue
            if result["status"] != "completed" or not heard:
                details = result.get("status_details") or {}
                code = (details.get("error") or {}).get("code", result["status"])
                raise RuntimeError(f"語音回覆未完成，狀態 {code}")
            return


# Name -> (window frames, voiced frames, minimum RMS, noise multiplier)
VAD_LEVELS = {
    "normal": (8, 5, 32, 1.8),
    "low": (12, 8, 55, 2.4),
    "very_low": (14, 10, 75, 3.0),
}
DEFAULT_VAD = "very_low"


def speech_turn(frames, vad, connected, *, sensitivity=DEFAULT_VAD, on_voice=None):
    """Gate locally, retaining at most 320 ms of pre-roll. Frames are 20 ms."""
    history = deque(maxlen=16)
    # Tighten only the onset gate. Preserve the end-of-turn detector.
    window, required, floor, ratio = VAD_LEVELS[sensitivity]
    votes = deque(maxlen=window)
    active = False
    quiet = 0
    noise = 18.0
    for frame in frames:
        if not connected():
            raise RuntimeError("連線已結束，請重啟程式。")
        rms = audioop.rms(frame, 2)
        speech = vad.is_speech(audioop.mul(frame, 2, 8), 16000)
        if not active:
            if not speech:
                noise += 0.03 * (min(rms, 150) - noise)
            history.append(frame)
            votes.append(speech and rms >= max(floor, ratio * noise))
            if sum(votes) < required:
                continue
            active = True
            if on_voice:
                on_voice()
            remaining = 1000 - len(history)
            print("偵測到人聲，收音中…", flush=True)
            yield from history
            continue
        quiet = 0 if speech and rms >= max(20, noise * 1.2) else quiet + 1
        yield frame
        remaining -= 1
        if quiet >= 33 or remaining <= 0:
            return
    raise RuntimeError("麥克風串流意外結束")


def hands_free(board, ws, sensitivity):
    with closing(board.stream()) as frames:
        yield from speech_turn(frames, webrtcvad.Vad(2), lambda: ws.close_code is None,
                               sensitivity=sensitivity, on_voice=lambda: board.link.write(b"V"))
    board.drain()
    print("等候 AI 回答…", flush=True)


def chat(board, key, push_to_talk, search_enabled):
    model = os.getenv("OPENAI_REALTIME_MODEL", "gpt-realtime-2.1")
    url = "wss://api.openai.com/v1/realtime?" + urlencode({"model": model})
    with connect(url, additional_headers={"Authorization": "Bearer " + key},
                 open_timeout=15, close_timeout=3, compression=None) as ws:
        configure(ws, os.getenv("OPENAI_REALTIME_VOICE", "marin"), search_enabled)
        def search_web(query):
            board.link.write(b"W")
            try:
                return web_lookup.lookup(query, key)
            finally:
                board.link.write(b"Y")

        search = search_web if search_enabled else None
        print("自動網路搜尋已啟用" if search_enabled else "網路搜尋已關閉", flush=True)
        sensitivity = os.getenv("VAD_SENSITIVITY", DEFAULT_VAD).strip().lower()
        if sensitivity not in VAD_LEVELS:
            sensitivity = DEFAULT_VAD
        if not push_to_talk:
            print("VAD 靈敏度：" + {"normal": "一般", "low": "較低", "very_low": "很低"}[sensitivity])
        mode = "按住 BOOT 說話" if push_to_talk else "免按鍵模式，請直接說話"
        print(f"{model} 已連線。{mode}。Ctrl+C 結束。", flush=True)
        while True:
            if push_to_talk:
                while not board.pressed():
                    if ws.close_code is not None:
                        raise RuntimeError("連線已結束，請重啟程式。")
                    time.sleep(.04)
                print("收音中…")
                frames = board.capture()
            else:
                frames = hands_free(board, ws, sensitivity)
            board.play(speech_gain(answer(ws, frames, search)))
            if not push_to_talk:
                time.sleep(.25)  # let loudspeaker reverberation decay
            print("可以繼續說話。", flush=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", default="COM7")
    parser.add_argument("--volume", type=int, choices=range(1, 5), default=4)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--offline", action="store_true")
    group.add_argument("--setup", action="store_true")
    group.add_argument('--push-to-talk', action='store_true')
    parser.add_argument('--no-search', action='store_true')
    args = parser.parse_args()
    load_dotenv(ENV, interpolate=False)
    if args.setup:
        key = getpass.getpass("OpenAI API Key（不顯示）: ").strip()
        if not key.startswith("sk-") or any(c.isspace() for c in key):
            raise SystemExit("金鑰格式不符，未儲存。")
        set_key(str(ENV), "OPENAI_API_KEY", key)
        print("已寫入本機 .env，尚未連線。")
        return
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not args.offline and not key:
        raise SystemExit("尚未設定 API Key。請先執行 robot.cmd --setup。")
    for attempt in range(3):
        try:
            with serial.Serial(args.port, 115200, timeout=2, write_timeout=2) as link:
                board = Board(link)
                board.set_volume(args.volume)
                print(f"USB 播放音量 {args.volume}/4")
                if args.offline:
                    print("離線測試，請說話 3 秒。", flush=True)
                    data = b"".join(board.capture(True))
                    if len(data) != 150 * FRAME:
                        raise RuntimeError("錄音不完整")
                    print("PCM bytes:", len(data), "RMS:", audioop.rms(data, 2))
                    board.play([audioop.mul(data, 2, 8)])
                    print("離線回放完成。")
                else:
                    try:
                        chat(board, key, args.push_to_talk, not args.no_search)
                    except KeyboardInterrupt:
                        link.write(b"Q")
                        raise
                    except Exception:
                        if link.is_open:
                            link.write(b"R")
                        raise
                link.write(b"Q")
            return
        except (StreamInterrupted, serial.SerialException):
            if args.offline or attempt == 2:
                raise
            print("USB 中斷，重新連線並開始新對話，不重送上一輪。", flush=True)
            time.sleep(2)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已停止。")
    except (OSError, RuntimeError, ValueError, WebSocketException) as exc:
        raise SystemExit(str(exc)) from None
