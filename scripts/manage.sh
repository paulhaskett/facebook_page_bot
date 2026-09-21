#!/bin/bash
# FB Dashboard management script
# Works on the Pi host via Docker Compose

set -e
cd /projects/fb-page-manager

case "$1" in
  start)
    docker compose up -d
    echo "Dashboard started. Check: http://$(hostname -I | awk '{print $1}'):8080"
    ;;
  stop)
    docker compose down
    echo "Dashboard stopped."
    ;;
  restart)
    docker compose down
    docker compose up -d --build
    echo "Dashboard restarted."
    ;;
  status)
    if curl -sf http://localhost:8080/health > /dev/null 2>&1; then
      echo "Dashboard is UP (port 8080)"
    else
      echo "Dashboard is DOWN"
    fi
    ;;
  logs)
    docker compose logs -f dashboard
    ;;
  rebuild)
    docker compose down
    docker compose build --no-cache
    docker compose up -d
    echo "Dashboard rebuilt and started."
    ;;
  *)
    echo "Usage: $0 {start|stop|restart|status|logs|rebuild}"
    exit 1
    ;;
esac
