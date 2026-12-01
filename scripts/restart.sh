#!/bin/bash
# Restart only the listener bound to the dashboard's dedicated port.
fuser -k 8080/tcp >/dev/null 2>&1 || true
sleep 2
cd /projects/fb-page-manager
/projects/fb-page-manager/venv/bin/python3 /projects/fb-page-manager/app.py >> /tmp/dashboard.log 2>&1 &
echo "Dashboard started, PID=$!"
sleep 3
if curl -sf http://localhost:8080/health > /dev/null 2>&1; then
    echo "✅ Dashboard is running"
else
    echo "❌ Dashboard failed to start"
    tail -40 /tmp/dashboard.log
fi
