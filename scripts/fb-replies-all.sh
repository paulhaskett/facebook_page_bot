#!/bin/bash
# Check and reply to comments for ALL active clients
# Called by cron every 2 hours

cd /projects/fb-page-manager

CLIENTS=$(/projects/fb-page-manager/venv/bin/python3 -c "
import sqlite3
conn = sqlite3.connect('dashboard.db')
c = conn.cursor()
c.execute('SELECT id FROM clients WHERE active = 1 AND paused = 0')
rows = [r[0] for r in c.fetchall()]
conn.close()
print(' '.join(str(r) for r in rows))
")

if [ -z "$CLIENTS" ]; then
    echo "$(date): No active clients"
    exit 0
fi

echo "$(date): Checking replies for clients: $CLIENTS"

for CLIENT_ID in $CLIENTS; do
    echo "--- Client $CLIENT_ID ---"
    /projects/fb-page-manager/venv/bin/python3 /projects/fb-page-manager/run_client.py "$CLIENT_ID" check_replies 2>&1
    sleep 2
done

echo "$(date): Done checking replies for all clients"
