#!/bin/bash
# Watchdog: check if Facebook dashboard is running on port 8080, restart if not
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/health)
if [ "$HTTP_CODE" = "200" ]; then
    exit 0
fi

# Dashboard is down, try to restart it
echo "$(date): Dashboard returned HTTP $HTTP_CODE, restarting..." >> /tmp/fb-watchdog.log

# Kill any existing flask process on port 8080
fuser -k 8080/tcp 2>/dev/null || true
sleep 2

# Restart
cd /projects/fb-page-manager
nohup /projects/fb-page-manager/venv/bin/python3 app.py > /tmp/fb-dashboard.log 2>&1 &
sleep 5

# Verify
NEW_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/health)
echo "$(date): After restart: HTTP $NEW_CODE" >> /tmp/fb-watchdog.log

[ "$NEW_CODE" = "200" ] && exit 0 || exit 1
