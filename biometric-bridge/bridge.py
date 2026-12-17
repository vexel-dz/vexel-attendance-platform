#!/usr/bin/env python3
"""Universal reader bridge -> Vexel device API.

Works with ANY reader that outputs text (badge / RFID / barcode / fingerprint
keyboard emulation), serial devices (turnstiles, older readers), SDK callbacks
(call punch() from the vendor sample) or network devices.

The bridge runs on the machine where the reader is plugged in (it needs the
device), and posts punches to the server over HTTP.

Examples:
  python bridge.py --source stdin
  python bridge.py --source serial --port COM3 --baud 9600
  python bridge.py --source serial --port /dev/ttyUSB0
  python bridge.py --source tcp --listen 0.0.0.0:9001
  python bridge.py --source file --path C:\\reader\\out.txt

Line format (optional direction):   EMP-0001 in
If no direction is given, the bridge toggles in -> out -> in per employee.

Environment:
  DEVICE_URL      default http://10.10.10.50/api/device/punch
  DEVICE_API_KEY  must match DEVICE_API_KEY in the server .env
"""
import argparse
import json
import os
import socket
import sys
import time
import urllib.request
from pathlib import Path
DEVICE_URL = os.environ.get("DEVICE_URL", "http://10.10.10.50/api/device/punch")
DEVICE_API_KEY = os.environ.get("DEVICE_API_KEY", "")
STATE_FILE = Path(__file__).resolve().parent / ".bridge_state.json"


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    try:
        STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


def punch(employee_code: str, direction: str, at: str | None = None) -> dict:
    payload = {"employee_code": employee_code, "direction": direction}
    if at:
        payload["at"] = at
    req = urllib.request.Request(
        DEVICE_URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Device-Key": DEVICE_API_KEY},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode())


def register(source: str, port: str) -> None:
    """Announce this bridge to the server so it appears on the Devices page."""
    url = DEVICE_URL.replace("/punch", "/register")
    payload = {"name": socket.gethostname(), "source": source, "port": port or ""}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Device-Key": DEVICE_API_KEY},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=5).read()
        print(f"registered with server: {source} {port or ''}")
    except Exception as exc:  # noqa: BLE001
        print(f"register failed: {exc}")


def punch_pin(pin: str) -> None:
    url = os.environ.get("PIN_URL") or DEVICE_URL.replace("/punch", "/pin")
    req = urllib.request.Request(
        url,
        data=json.dumps({"pin": pin}).encode(),
        headers={"Content-Type": "application/json", "X-Device-Key": DEVICE_API_KEY},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            print(f"PIN punch: {resp.read().decode()[:120]}")
    except Exception as exc:  # noqa: BLE001
        print(f"PIN punch error: {exc}")


def handle_line(line: str) -> None:
    parts = line.strip().split()
    if not parts:
        return
    if parts[0].upper() == "PIN" and len(parts) >= 2:
        punch_pin(parts[1])
        return
    code = parts[0].upper()
    direction = parts[1].lower() if len(parts) > 1 and parts[1].lower() in ("in", "out") else None
    if direction is None:
        state = load_state()
        direction = "out" if state.get(code) == "in" else "in"
        state[code] = direction
        save_state(state)
    try:
        result = punch(code, direction)
        print(f"{code} {direction}: {result}")
    except Exception as exc:  # noqa: BLE001 - bridge keeps running
        print(f"{code} {direction}: error {exc}")


def run_stdin() -> None:
    for line in sys.stdin:
        handle_line(line)


def run_serial(port: str, baud: int) -> None:
    import serial  # pyserial, only needed for serial mode

    with serial.Serial(port, baud, timeout=1) as ser:
        buffer = b""
        while True:
            chunk = ser.read(64)
            if not chunk:
                continue
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                handle_line(line.decode(errors="ignore"))


def run_tcp(listen: str) -> None:
    host, _, port = listen.rpartition(":")
    with socket.create_server((host or "0.0.0.0", int(port))) as server:
        print(f"listening on {host or '0.0.0.0'}:{port}")
        while True:
            conn, _addr = server.accept()
            with conn:
                buffer = b""
                while True:
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    buffer += chunk
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        handle_line(line.decode(errors="ignore"))


def run_file(path: str) -> None:
    p = Path(path)
    p.touch(exist_ok=True)
    with p.open("r", encoding="utf-8", errors="ignore") as fh:
        fh.seek(0, os.SEEK_END)
        while True:
            line = fh.readline()
            if line:
                handle_line(line)
            else:
                time.sleep(0.5)


def find_serial_port() -> str | None:
    import glob

    for pattern in ("/dev/ttyUSB*", "/dev/ttyACM*", "/dev/serial/by-id/*"):
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[0]
    try:
        from serial.tools import list_ports

        ports = list(list_ports.comports())
        if ports:
            return ports[0].device
    except Exception:
        pass
    return None


def run_auto(baud: int) -> None:
    """No configuration needed: use any USB-serial reader found, else stdin."""
    port = find_serial_port()
    if port:
        print(f"auto-detected reader on {port}")
        run_serial(port, baud)
    else:
        print("no serial reader found - reading stdin")
        run_stdin()


def run_evdev(device_path: str) -> None:
    """Read a HID keyboard-emulating reader on Linux (/dev/input/eventX).

    The fingerprint dongle / badge reader types the code like a keyboard;
    this mode reads the raw input events without needing a focused window.
    Requires read permission on the device (add the user to the 'input' group).
    """
    import struct

    fmt = "llHHi"
    size = struct.calcsize(fmt)
    keymap = {
        2: "1", 3: "2", 4: "3", 5: "4", 6: "5", 7: "6", 8: "7", 9: "8", 10: "9", 11: "0",
        16: "q", 17: "w", 18: "e", 19: "r", 20: "t", 21: "y", 22: "u", 23: "i", 24: "o", 25: "p",
        30: "a", 31: "s", 32: "d", 33: "f", 34: "g", 35: "h", 36: "j", 37: "k", 38: "l",
        44: "z", 45: "x", 46: "c", 47: "v", 48: "b", 49: "n", 50: "m", 12: "-",
    }
    enter_key = 28
    buffer = ""
    print(f"reading HID events from {device_path}")
    with open(device_path, "rb") as dev:
        while True:
            data = dev.read(size)
            if len(data) < size:
                continue
            _sec, _usec, etype, code, value = struct.unpack(fmt, data)
            if etype != 1 or value != 1:  # EV_KEY press events only
                continue
            if code == enter_key:
                if buffer:
                    handle_line(buffer)
                buffer = ""
            elif code in keymap:
                buffer += keymap[code]


def main() -> None:
    parser = argparse.ArgumentParser(description="Universal reader bridge for Vexel Attendance")
    parser.add_argument("--source", choices=["auto", "stdin", "serial", "tcp", "file", "evdev"], default="auto")
    parser.add_argument("--port", help="serial port, e.g. COM3 or /dev/ttyUSB0")
    parser.add_argument("--baud", type=int, default=9600)
    parser.add_argument("--listen", default="0.0.0.0:9001", help="host:port for tcp mode")
    parser.add_argument("--path", help="file to follow in file mode")
    parser.add_argument("--device", default="/dev/input/event0", help="input device for evdev mode")
    args = parser.parse_args()

    port_desc = {
        "auto": "auto",
        "serial": args.port or "/dev/ttyUSB0",
        "tcp": args.listen,
        "file": args.path or "reader.txt",
        "evdev": args.device,
        "stdin": "stdin",
    }[args.source]
    register(args.source, port_desc)

    if args.source == "auto":
        run_auto(args.baud)
    elif args.source == "serial":
        run_serial(args.port or "/dev/ttyUSB0", args.baud)
    elif args.source == "tcp":
        run_tcp(args.listen)
    elif args.source == "file":
        run_file(args.path or "reader.txt")
    elif args.source == "evdev":
        run_evdev(args.device)
    else:
        run_stdin()


if __name__ == "__main__":
    main()
