#!/usr/bin/env bash
# Local dev stack with demo data (see docker-compose.local.yml).
#
#   scripts/dev.sh up       build, start, migrate and seed; prints the URL
#   scripts/dev.sh seed     wipe and re-create the demo user's data
#   scripts/dev.sh logs     follow logs (optionally: logs frontend)
#   scripts/dev.sh down     stop (keeps the database volume)
#   scripts/dev.sh nuke     stop and delete the dev volumes
#   scripts/dev.sh exec …   run a command in the backend container
set -euo pipefail

cd "$(dirname "$0")/.."
PORT="${DEV_FRONTEND_PORT:-3300}"
compose() {
  docker compose -p wardrowbe-dev \
    -f docker-compose.yml -f docker-compose.dev.yml -f docker-compose.local.yml "$@"
}

wait_for_backend() {
  for _ in $(seq 1 60); do
    if compose exec -T backend curl -sf http://localhost:8000/api/v1/health >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "backend did not become healthy; see: scripts/dev.sh logs backend" >&2
  return 1
}

case "${1:-up}" in
  up)
    compose up -d --build
    wait_for_backend
    compose exec -T backend alembic upgrade head
    compose exec -T backend python scripts/seed_demo.py
    echo
    echo "Wardrowbe dev: http://localhost:${PORT}  (dev login: demo@wardrowbe.local)"
    echo "First page load compiles for a while; frontend logs: scripts/dev.sh logs frontend"
    ;;
  seed)
    compose exec -T backend python scripts/seed_demo.py
    ;;
  logs)
    shift
    compose logs -f "$@"
    ;;
  down)
    compose down
    ;;
  nuke)
    compose down -v
    ;;
  exec)
    shift
    compose exec backend "$@"
    ;;
  *)
    echo "usage: $0 {up|seed|logs [service]|down|nuke|exec <cmd>}" >&2
    exit 2
    ;;
esac
