#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEMO_DB="/tmp/aquaintel_submission_demo.db"

echo "1. Preparing isolated demo SQLite database at ${DEMO_DB} (never modifies aquaintel.db)..."
"${ROOT_DIR}/backend/venv/bin/python" "${ROOT_DIR}/scripts/prepare_isolated_demo_db.py" --reset

echo "2. Building frontend production bundle..."
npm --prefix "${ROOT_DIR}/frontend" run build

echo "3. Starting AquaIntel FastAPI backend on http://127.0.0.1:8000 ..."
cd "${ROOT_DIR}/backend"
MPLCONFIGDIR="/tmp/aquaintel_mplconfig" \
DATABASE_URL="sqlite:///${DEMO_DB}" \
DEMO_MODE="True" \
ENVIRONMENT="development" \
TORCH_HOME="${ROOT_DIR}/ai/artifacts/vision/phase4d5_2/pretrained_cache" \
"${ROOT_DIR}/backend/venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port 8000 &
BACK_PID=$!

echo "4. Starting AquaIntel frontend preview on http://127.0.0.1:5173 ..."
cd "${ROOT_DIR}"
npm --prefix "${ROOT_DIR}/frontend" run preview -- --host 127.0.0.1 --port 5173 &
FRONT_PID=$!

cleanup() {
  kill "${BACK_PID}" "${FRONT_PID}" 2>/dev/null || true
}
trap cleanup EXIT

echo ""
echo "AquaIntel Submission Demo Running:"
echo "  Frontend UI: http://127.0.0.1:5173"
echo "  Backend API: http://127.0.0.1:8000/docs"
echo "  Sign in via the seeded operator/admin profile configured in seed_data.py"
echo "Press Ctrl+C to stop both services."
wait
