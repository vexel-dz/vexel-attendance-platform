@echo off
REM Universal reader bridge - run on the PC where the reader is plugged in.
REM Requires Python 3 on this machine (https://www.python.org/downloads/windows/).
cd /d "%~dp0"
py -3 bridge.py --source auto %*
