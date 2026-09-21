#!/usr/bin/env bash
# Blog-to-Facebook cron wrapper
set -e

export HOME=/opt/data/home

cd /projects/fb-page-manager
bash /projects/fb-page-manager/scripts/blog-to-fb.sh
