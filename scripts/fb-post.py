#!/projects/fb-page-manager/venv/bin/python3
import subprocess, sys
result = subprocess.run([sys.executable, '/projects/fb-page-manager/run_client.py'], capture_output=True, text=True)
print(result.stdout)
if result.returncode != 0:
    print(result.stderr, file=sys.stderr)
sys.exit(result.returncode)
