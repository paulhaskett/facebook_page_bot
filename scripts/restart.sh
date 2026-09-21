#!/bin/bash
# Restart the FB Dashboard
pkill -f "python3 /projects/fb-page-manager/app.py" 2>/dev/null
sleep 2
cd /projects/fb-page-manager
/projects/fb-page-manager/venv/bin/python3 /projects/fb-page-manager/app.py >> /tmp/dashboard.log 2>&1 &
echo "Dashboard started, PID=$!"
sleep 3
if curl -s http://localhost:8080/api/personalities > /dev/null 2>&1; then
    echo "✅ Dashboard is running"
else
    echo "❌ Dashboard failed to start"
    cat /tmp/dashboard.log
fi
