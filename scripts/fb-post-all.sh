#!/bin/bash
# Post to Facebook for ALL active clients
# Called by cron at 9am, 1pm, 7pm UTC

cd /projects/fb-page-manager

# Get list of active, non-pause clients
CLIENTS=$(/projects/fb-page-manager/venv/bin/python3 -c "
import sqlite3, json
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

echo "$(date): Posting for clients: $CLIENTS"

for CLIENT_ID in $CLIENTS; do
    echo "--- Client $CLIENT_ID ---"
    /projects/fb-page-manager/venv/bin/python3 /projects/fb-page-manager/run_client.py "$CLIENT_ID" post 2>&1
    sleep 2
done

echo "$(date): Done posting for all clients"
