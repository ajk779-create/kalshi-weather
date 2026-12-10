#!/bin/bash
set -u

DIR="$HOME/kalshi-weather"
PY="$DIR/.venv/bin/python3"
LOG="$DIR/data/pipeline.log"
DRIVE_DIR="$HOME/Library/CloudStorage/GoogleDrive-arun.j.karthikeyan@gmail.com/My Drive/kalshi-weather"

sleep 10
cd "$DIR" || exit 1
echo "=== RUN $(date) ($*) ===" >> "$LOG"

if [ "${1:-}" != "--settle-only" ]; then
    "$PY" live_logger.py >> "$LOG" 2>&1
fi

"$PY" live_logger.py --settle >> "$LOG" 2>&1
"$PY" build_dashboard.py --no-open >> "$LOG" 2>&1
"$PY" paper_tracker.py >> "$LOG" 2>&1

if [ -d "$DRIVE_DIR" ]; then
    cp -f "$DIR"/data/live_*.csv "$DRIVE_DIR/" >> "$LOG" 2>&1
else
    echo "Drive folder not mounted: $DRIVE_DIR" >> "$LOG"
fi
