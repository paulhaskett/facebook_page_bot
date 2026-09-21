#!/usr/bin/env bash
# Blog-to-Facebook pipeline runner
set -e

cd /projects/fb-page-manager

# Run the pipeline with its venv
/projects/fb-page-manager/scripts/blog-fb-env/bin/python /projects/fb-page-manager/scripts/blog-to-fb.py
