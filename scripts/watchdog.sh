#!/bin/bash
# Watchdog: restart FB dashboard if it dies
if ! pgrep -f "python3 /projects/fb-page-manager/app.py" > /dev/null 2>&1; then
    cd /projects/fb-page-manager
    nohup /projects/fb-page-manager/venv/bin/python3 /projects/fb-page-manager/app.py >> /tmp/dashboard.log 2>&1 &
    echo "$(date): Restarted dashboard, PID=$!" >> /tmp/dashboard-watchdog.log
fi
