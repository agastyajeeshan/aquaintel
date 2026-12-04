#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEMO_DB="/tmp/${AQUAINTEL_DEMO_DB_NAME:-aquaintel_submission_demo.db}"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5174}"

echo "1. Preparing isolated demo SQLite database at ${DEMO_DB} (never modifies aquaintel.db)..."
"${ROOT_DIR}/backend/venv/bin/python" "${ROOT_DIR}/scripts/prepare_isolated_demo_db.py"

echo "2. Building frontend production bundle..."
npm --prefix "${ROOT_DIR}/frontend" run build

echo "3. Starting AquaIntel FastAPI backend on http://127.0.0.1:${BACKEND_PORT} ..."
cd "${ROOT_DIR}/backend"
MPLCONFIGDIR="/tmp/aquaintel_mplconfig" \
DATABASE_URL="sqlite:///${DEMO_DB}" \
DEMO_MODE="True" \
ENVIRONMENT="development" \
TORCH_HOME="${ROOT_DIR}/ai/artifacts/vision/phase4d5_2/pretrained_cache" \
"${ROOT_DIR}/backend/venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port "${BACKEND_PORT}" &
BACK_PID=$!
FRONT_PID=
cleanup() {
  kill "${BACK_PID}" 2>/dev/null || true
  if [[ -n "${FRONT_PID}" ]]; then
    kill "${FRONT_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

echo "Waiting for backend API readiness..."
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${BACKEND_PORT}/api/farms/overview" >/dev/null 2>&1; then
    echo "Backend API verified reachable at http://127.0.0.1:${BACKEND_PORT}/api/farms/overview"
    break
  fi
  if ! kill -0 "${BACK_PID}" 2>/dev/null; then
    echo "Backend process exited unexpectedly." >&2
    exit 1
  fi
  sleep 1
done
curl -fsS "http://127.0.0.1:${BACKEND_PORT}/api/farms/overview" >/dev/null

echo "4. Starting AquaIntel frontend preview on http://127.0.0.1:${FRONTEND_PORT} ..."
cd "${ROOT_DIR}"
AQUAINTEL_BACKEND_PORT="${BACKEND_PORT}" npm --prefix "${ROOT_DIR}/frontend" run preview -- --host 127.0.0.1 --port "${FRONTEND_PORT}" --strictPort &
FRONT_PID=$!

for i in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:${FRONTEND_PORT}/api/farms/overview" >/dev/null 2>&1; then
    echo "Frontend -> Backend proxy verified at http://127.0.0.1:${FRONTEND_PORT}/api/farms/overview"
    break
  fi
  sleep 1
done
curl -fsS "http://127.0.0.1:${FRONTEND_PORT}/api/farms/overview" >/dev/null

echo ""
echo "AquaIntel Submission Demo Running:"
echo "  Frontend UI: http://127.0.0.1:${FRONTEND_PORT}/"
echo "  Backend API: http://127.0.0.1:${BACKEND_PORT}/docs"
echo "  Sign in via the seeded demo accounts defined in backend/app/seed_data.py"
echo "Press Ctrl+C to stop both services."
wait
