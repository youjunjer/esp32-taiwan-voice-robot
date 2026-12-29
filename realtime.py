"""ESP32-S3 USB to OpenAI Realtime. No audio or conversations are saved."""
import argparse
from array import array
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

    def read(self, n=1):
        data = self.link.read(n)
        if len(data) != n:
            raise RuntimeError("USB 傳輸逾時，請重新啟動程式。")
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


def configure(ws, voice):
    if event(ws)["type"] != "session.created":
        raise RuntimeError("未收到 session.created")
    send(ws, "session.update", session={
        "type": "realtime", "output_modalities": ["audio"],
        "instructions": "你是台灣的語音聊天機器人。請用自然親切的台灣國語和台灣常用詞回答，預設一到三句。聽不清楚就請對方再說一次。",
        "audio": {"input": {"format": PCM, "turn_detection": None},
                  "output": {"format": PCM, "voice": voice}},
    })
    while event(ws)["type"] != "session.updated":
        pass


def answer(ws, frames):
    state = None
    for frame in frames:
        amplified = audioop.mul(frame, 2, 8)
        data, state = audioop.ratecv(amplified, 2, 1, 16000, 24000, state)
        send(ws, "input_audio_buffer.append", audio=base64.b64encode(data).decode())
    send(ws, "input_audio_buffer.commit")
    send(ws, "response.create")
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
            if result["status"] != "completed" or not heard:
                details = result.get("status_details") or {}
                code = (details.get("error") or {}).get("code", result["status"])
                raise RuntimeError(f"語音回覆未完成，狀態 {code}")
            return


def chat(board, key):
    model = os.getenv("OPENAI_REALTIME_MODEL", "gpt-realtime-2.1")
    url = "wss://api.openai.com/v1/realtime?" + urlencode({"model": model})
    with connect(url, additional_headers={"Authorization": "Bearer " + key},
                 open_timeout=15, close_timeout=3, compression=None) as ws:
        configure(ws, os.getenv("OPENAI_REALTIME_VOICE", "marin"))
        print(f"{model} 已連線。按住 BOOT 說話，放開後等候回答。Ctrl+C 結束。")
        while True:
            while not board.pressed():
                if ws.close_code is not None:
                    raise RuntimeError("連線已結束，請重啟程式。")
                time.sleep(.04)
            print("收音中…")
            board.play(speech_gain(answer(ws, board.capture())))
            print("可以繼續說話。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", default="COM7")
    parser.add_argument("--volume", type=int, choices=range(1, 5), default=2)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--offline", action="store_true")
    group.add_argument("--setup", action="store_true")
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
            chat(board, key)
        link.write(b"Q")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已停止。")
    except (OSError, RuntimeError, ValueError, WebSocketException) as exc:
        raise SystemExit(str(exc)) from None
