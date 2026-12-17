# Universal reader bridge

The platform accepts **any** attendance reader. Two placement options:

## Option 1 - reader plugged into any PC on the LAN (recommended)
Run the bridge on the machine where the reader is:

```bash
# Windows:  double-click bridge.bat  (or: py -3 bridge.py --source auto)
# Linux:    ./bridge.sh   (or: python3 bridge.py --source auto)
```

It auto-detects the reader (USB-serial, COM port) and posts punches to the
server (`DEVICE_URL`, default `http://10.10.10.50/api/device/punch`) with
`DEVICE_API_KEY`.

## Option 2 - reader plugged into the server itself
On the server, with the reader available as `/dev/ttyUSB0`:

```bash
docker compose --profile bridge up -d bridge
```

(The `bridge` service is defined in `docker-compose.yml`; change the
`devices:` mapping if your reader shows up as `/dev/ttyACM0` or a HID device.)

## Modes

```bash
python bridge.py --source auto                      # detect (default)
python bridge.py --source stdin                     # pipe lines:  EMP-0001 in
python bridge.py --source serial --port COM3
python bridge.py --source serial --port /dev/ttyUSB0
python bridge.py --source tcp --listen 0.0.0.0:9001  # devices that push over TCP
python bridge.py --source file --path reader.log     # SDK that writes a log file
python bridge.py --source evdev --device /dev/input/event3  # Linux HID reader
```

- A line can be `EMP-0001 in` / `EMP-0001 out`, or just `EMP-0001`:
  the bridge toggles check-in → check-out automatically per employee.
- Serial mode needs `pip install pyserial`; the other modes are dependency-free.
- For vendor SDKs: in the SDK's identify callback, call `punch(code, "in")`.

## Fingerprint / face readers

- Keyboard-emulating (many USB dongles): works directly, no bridge needed -
  the kiosk page captures their keystrokes.
- SDK-only: adapt the callback in `bridge.py` to your SDK once; the platform
  side never changes.
- ZKTeco terminals: no bridge at all - the device pushes to the portal
  (ADMS/iclock), matched by the employee "device PIN".
