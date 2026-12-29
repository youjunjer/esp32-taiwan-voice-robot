"""Local serial test for the VoiceRobot Arduino sketch. Requires pyserial."""
import argparse
import re
import time
import serial

def run(port, command):
    with serial.Serial(port, 115200, timeout=0.4) as link:
        link.dtr = False
        link.rts = True
        time.sleep(0.15)
        link.reset_input_buffer()
        link.rts = False
        deadline = time.monotonic() + 20
        started = False
        rows = {"L": [], "R": []}
        while time.monotonic() < deadline:
            line = link.readline().decode("ascii", "replace").strip()
            if not line:
                continue
            if line.startswith(("Flash=", "READY", "I2S INIT ERROR", "Guru Meditation")) or started:
                print(line, flush=True)
            if line.startswith("READY") and not started:
                link.write(command.encode("ascii"))
                started = True
            if "ERROR" in line:
                raise SystemExit("Device reported an error")
            match = re.fullmatch(r"tone=(\d+) channel=([LR]) RMS=([\d.]+) A750=([\d.]+) A1250=([\d.]+)", line)
            if match:
                hz, ch, rms, lo, hi = match.groups()
                rows[ch].append((int(hz), float(rms), float(lo), float(hi)))
            if started and line == "DONE":
                break
        else:
            raise SystemExit("Timeout waiting for VoiceRobot")
    if command == "t":
        for ch, data in rows.items():
            if [v[0] for v in data] != [0,750,1250,0]:
                raise SystemExit("Incomplete measurements")
            a, b, c, d = data
            low = b[2] / max(1, a[2], c[2], d[2])
            high = c[3] / max(1, a[3], b[3], d[3])
            result = "DETECTED" if min(low, high) >= 4 else "INCONCLUSIVE"
            print(f"{ch} 750Hz={low:.1f}x 1250Hz={high:.1f}x {result}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["m","t","l","r","c"], default="m", nargs="?")
    parser.add_argument("--port", default="COM7")
    args = parser.parse_args()
    run(args.port, args.command)
