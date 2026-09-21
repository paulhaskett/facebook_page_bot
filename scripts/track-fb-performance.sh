#!/usr/bin/env bash
# Track performance for all FB Dashboard clients
# Called by cron daily at 8am
export HOME=/opt/data/home
export PATH=/projects/fb-page-manager/venv/bin:/usr/bin:/bin:$PATH
cd /projects/fb-page-manager || exit 1
/projects/fb-page-manager/venv/bin/python3 track_performance.py
