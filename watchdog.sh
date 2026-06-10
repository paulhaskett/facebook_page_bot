#!/bin/bash
# Watchdog: restart FB dashboard if it dies
if ! pgrep -f "python3 /opt/data/fb-dashboard/app.py" > /dev/null 2>&1; then
    cd /opt/data/fb-dashboard
    nohup /opt/data/fb-dashboard-env/bin/python3 /opt/data/fb-dashboard/app.py >> /tmp/dashboard.log 2>&1 &
    echo "$(date): Restarted dashboard, PID=$!" >> /tmp/dashboard-watchdog.log
fi
