# AquaIntel — Deployment & Operations Guide

This guide covers deployment options for AquaIntel, including local development, Docker Compose containerization, and production PostgreSQL configuration.

---

## 1. Quickstart (Local Development)

### Prerequisites:
- Python 3.10+ (Tested on Python 3.15)
- Node.js 18+ (Tested on Node.js v24)
- npm 9+

### Environment Setup:
```bash
cp .env.example .env
```

### Backend Startup:
```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python run.py
```
*API running on `http://localhost:8000`*

### Frontend Startup:
```bash
cd frontend
npm install
npm run dev
```
*Application running on `http://localhost:5173`*

---

## 2. Container staging

Compose runs a production-configured backend and PostgreSQL behind the frontend NGINX proxy. The frontend listens only on loopback port 3000. PostgreSQL and the backend have no published host ports. Use an empty production database or a reviewed production migration. Keep demo databases and credentials out of production.

Create a private deployment environment file on the staging host. These commands create hexadecimal credentials suitable for both Compose interpolation and the PostgreSQL connection URL. Run the file creation once for a new deployment.

```bash
(umask 077; set -o noclobber
  {
    printf 'AQUAINTEL_SECRET_KEY=%s\n' "$(openssl rand -hex 48)"
    printf 'AQUAINTEL_POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 32)"
  } > .env.production
)
docker compose --env-file .env.production config --quiet
docker compose --env-file .env.production up --build -d --wait
curl -fsS http://127.0.0.1:3000/api/ready
```

Provision the first real farm and account from the deployment shell. The command prompts for the password without echoing it and refuses to provision a database that already contains farms or users.

```bash
docker compose --env-file .env.production exec backend python -m app.bootstrap_production \
  --farm 'Farm name' --location 'Farm location' --area-ha 10 \
  --username farm-admin --email admin@example.com
```

At `http://127.0.0.1:3000`, verify login with the provisioned account and the expected application data. Verify an unauthenticated request to `/api/auth/me` receives HTTP 401. Production disables public account creation, the development-only password reset flow and simulated WebSocket telemetry. The frontend uses same-origin API requests. Native mobile clients require the final HTTPS base URL and a separate device smoke test.

The optional `iot` Compose profile enables Mosquitto on the container network with anonymous access disabled. Provision a Mosquitto password file readable by the container account and set `AQUAINTEL_MQTT_PASSWORD_FILE` to its host path. Leave this profile off for a web-only deployment. Physical integration requires its own validation.

## 3. Public release

After staging validation, configure a TLS reverse proxy for the deployment hostname to forward to `127.0.0.1:3000` on the same host. Verify the HTTPS sign-in flow, API, backups and recovery on that host. Keep the private environment file and production database backups out of the source tree and submission archives. Provision production users through a trusted operational process.

The local academic demo still uses `./scripts/start_submission_demo.sh` and its isolated SQLite database.
