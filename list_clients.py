import sqlite3
conn = sqlite3.connect('/opt/data/fb-dashboard/dashboard.db')
rows = conn.execute('SELECT id, name, active, paused FROM clients WHERE active=1').fetchall()
for r in rows:
    print(r)
conn.close()
