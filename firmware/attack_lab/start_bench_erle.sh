#!/bin/bash
# Start the PUSHPAK firmware on an Erle-Brain 3 for bench tests (props off!).
# Usage on the board:  ~/pushpak/start_bench_erle.sh <PC-IP>
# Sends MAVLink to the PC: 14550 trusted GCS, 14551 rogue/attack link, 14552 SPIDERS GCS (watch only).
# Uses its own parameter storage (./storage), so Erle's normal configuration is not touched.
# The whole console is also saved to logs/console-<time>.txt (and logs/console-latest.txt).
PC="$1"
if [ -z "$PC" ]; then
    echo "usage: $0 <PC-IP>"
    exit 1
fi
cd "$(dirname "$0")" || exit 1
mkdir -p storage logs scripts

# Two autopilots on the same IMU corrupt each other's FIFO reads ("MPU: temp reset" flood).
OTHER=$(pgrep -a -f "arducopter|ArduCopter|APMrover|ArduPlane" | grep -v "$0" | grep -v pgrep)
if [ -n "$OTHER" ]; then
    echo "ERROR: another autopilot is already running:"
    echo "$OTHER"
    echo "Stop it first (sudo systemctl stop <service>, or sudo kill <pid>)."
    exit 1
fi

LOG="logs/console-$(date +%Y%m%d-%H%M%S).txt"
ln -sf "$(basename "$LOG")" logs/console-latest.txt
CMD="sudo ./arducopter_pxfmini --serial0 udp:$PC:14550 --serial1 udp:$PC:14551 --serial2 udp:$PC:14552 \
--defaults bench.parm --storage-directory $PWD/storage --log-directory $PWD/logs"
echo "starting arducopter_pxfmini -> $PC (Ctrl+C to stop); console saved to $LOG"
if command -v script > /dev/null; then
    # 'script' gives the program a terminal (line-by-line output) and writes everything to the log
    exec script -q -f -c "$CMD" "$LOG"
else
    echo "('script' not installed: console is not saved)"
    exec $CMD
fi
