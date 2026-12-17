#!/usr/bin/env bash
# Universal reader bridge - run on the machine where the reader is plugged in.
cd "$(dirname "$0")"
exec python3 bridge.py --source auto "$@"
