#!/usr/bin/env python3
"""Example bridge: USB fingerprint/face reader SDK -> Vexel device API.

Vendor SDKs differ; this shows the shape: when the reader identifies an
employee, call punch(employee_code, direction) which posts to the API.

Run:
  set DEVICE_URL / DEVICE_API_KEY, then pipe lines like 'EMP-0001 in'
"""
import json
import os
import sys
import urllib.request

DEVICE_URL = os.environ.get("DEVICE_URL", "http://10.10.10.50/api/device/punch")
DEVICE_API_KEY = os.environ.get("DEVICE_API_KEY", "")


def punch(employee_code, direction, at=None):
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


if __name__ == "__main__":
    for line in sys.stdin:
        parts = line.split()
        if len(parts) >= 2:
            try:
                print(punch(parts[0], parts[1].lower()))
            except Exception as exc:  # noqa: BLE001 - demo bridge keeps running
                print("error:", exc)
