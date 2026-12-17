#!/usr/bin/env bash
# Detect attendance readers connected to this machine and load the driver if needed.
# Works on the server (Ubuntu) or any Linux machine with a reader plugged in.
# On Windows clients: check Device Manager (Ports / USB) instead.
set -uo pipefail

echo "== USB devices =="
if command -v lsusb >/dev/null 2>&1; then lsusb; else echo "(lsusb missing: sudo apt install usbutils)"; fi

echo
echo "== USB serial ports =="
if [ -d /dev/serial/by-id ]; then ls -l /dev/serial/by-id; else echo "none"; fi
ls /dev/ttyUSB* /dev/ttyACM* 2>/dev/null || true

echo
echo "== Keyboard / HID readers =="
if [ -d /dev/input/by-id ]; then
  ls /dev/input/by-id | grep -Ei 'kbd|keyboard|hid' || echo "none"
else
  echo "none"
fi

echo
echo "== Bridge listening (tcp mode) =="
if command -v ss >/dev/null 2>&1; then
  ss -lnt | grep -E ':9001' || echo "nothing on :9001"
else
  echo "ss not available"
fi

echo
echo "== Kernel drivers =="
chip_for_usb() {
  case "$1" in
    1a86:*) echo "ch341" ;;    # CH340 / CH341
    0403:*) echo "ftdi_sio" ;; # FTDI
    10c4:*) echo "cp210x" ;;   # Silicon Labs
    067b:*) echo "pl2303" ;;   # Prolific
    *) echo "" ;;
  esac
}

USB_IDS=""
if command -v lsusb >/dev/null 2>&1; then
  USB_IDS=$(lsusb | sed -nE 's/.*ID ([0-9a-f]{4}:[0-9a-f]{4}).*/\1/p')
fi

FOUND=0
for id in $USB_IDS; do
  driver=$(chip_for_usb "$id")
  [ -z "$driver" ] && continue
  FOUND=1
  if lsmod | grep -q "^${driver} "; then
    echo "$id -> $driver (already loaded)"
  else
    echo "$id -> $driver (not loaded), loading..."
    if sudo modprobe "$driver" 2>/dev/null; then
      echo "  loaded"
    else
      echo "  modprobe failed, trying linux-modules-extra..."
      if sudo apt-get install -y "linux-modules-extra-$(uname -r)" >/dev/null 2>&1 && sudo modprobe "$driver"; then
        echo "  loaded after install"
      else
        echo "  could not load (no internet / package missing) - install the driver manually"
      fi
    fi
  fi
done
[ "$FOUND" -eq 0 ] && echo "no known USB-serial chip detected"

echo
echo "== Summary =="
echo "Serial ports: $(ls /dev/ttyUSB* /dev/ttyACM* 2>/dev/null | tr '\n' ' ')"
echo "Next: start the bridge, e.g.  python bridge.py --source serial --port <PORT>"
