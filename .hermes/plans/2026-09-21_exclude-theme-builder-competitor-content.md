# Exclude competitor theme-builder content

## Goal
Prevent the Facebook Page Manager from queueing promotional Divi/Elementor theme-builder articles for PDH while retaining general WordPress and WooCommerce content.

## Files affected
- `/home/pi/Projects/fb-page-manager/scripts/blog-to-fb.py`
- `/home/pi/Projects/fb-page-manager/test_blog_pipeline.py`

## Tasks
1. Add a deterministic competitor-content rejection list to the PDH article gate, covering Divi/Elegant Themes and Elementor.
2. Add tests proving competitor posts are rejected while ordinary WordPress theme content remains allowed.
3. Run the focused pipeline tests and verify the existing database history is unchanged.

## Implementation
The rejection runs after text assembly and before the existing direct WordPress/WooCommerce allowlist. It checks titles, categories, source, URL, summary, and description, so competitor articles are rejected even when they contain WordPress keywords.

## Verification
```bash
cd /home/pi/Projects/fb-page-manager
python3 -m unittest -v test_blog_pipeline.py
python3 - <<'PY'
import sqlite3
c = sqlite3.connect('dashboard.db')
print(c.execute('select count(*) from posts').fetchone()[0])
PY
```
Expected: all pipeline tests pass; the posts row count is read successfully and no database write occurs.
