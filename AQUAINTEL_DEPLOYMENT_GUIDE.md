# AquaIntel hosted academic demo

The deployment uses the existing repository on branch `codex/aquaintel-cloud-demo`. Render serves FastAPI with one CPU worker and a separate PostgreSQL database. Vercel builds the existing Vite frontend. The local demo remains available on `http://127.0.0.1:5174/`.

## Render

1. Sign in at [Render Dashboard](https://dashboard.render.com/) with your GitHub account. Grant the Render GitHub app access to the AquaIntel repository only.
2. Create a Blueprint from the deployment branch and `render.yaml`. Review the preview for one free web service and one free PostgreSQL database before creating resources. The blueprint supplies the internal PostgreSQL URL and generates the backend signing key.
3. Supply a random faculty password of 16–72 UTF-8 bytes directly in the Render dashboard. For the frontend origin field, use your reserved Vercel HTTPS URL. If it is unknown, leave the allowed origins empty initially and fill in the exact origin after Vercel assigns it. Share the faculty password through an approved password manager or another private mechanism.
4. Verify the Render HTTPS service at `/ready` and `/api/health`. Check that the database is connected and the application reports hosted simulation. The free instance can cold-start after idle time. Render documents a 30-day expiration for free PostgreSQL.

## Vercel

1. Sign in at [Vercel](https://vercel.com/login), import the same repository, and select the deployment branch for this project. Set Root Directory to `frontend`.
2. Set `VITE_API_BASE_URL` to the verified Render HTTPS URL followed by `/api`. The frontend derives the secure WebSocket URL from it. Supply no credentials as Vite variables.
3. Deploy using the eligible free plan. Copy the assigned frontend origin into Render's `AQUAINTEL_FRONTEND_ORIGINS` and redeploy the backend. Use exact HTTPS origins and no wildcards.
4. Sign in as `faculty`, validate the main workflows and upload a permitted specimen image. The raw training corpus and large checkpoints are excluded, so use image upload for hosted AI checks. Public account creation, actuator commands, and model training and promotion are disabled.

## Recovery and mobile

Use Render's deployment history and Vercel's deployment rollback to return to the last verified revision. Restore released environment variables separately if they changed. Never copy the private local database into the hosted database. When the instance wakes slowly, wait for `/ready` before retrying the frontend. If the free memory ceiling is exceeded, keep the local demo available and stage full-feature CPU inference on a target with a larger measured memory allowance. Do not select a paid plan without approval.

For mobile staging, set `EXPO_PUBLIC_API_URL` to the actual Render HTTPS URL followed by `/api/v1`, then run a device test. No app-store release is part of this process.

[Render free tier](https://render.com/docs/free) · [Render Blueprint reference](https://render.com/docs/blueprint-spec) · [Vercel Vite configuration](https://vercel.com/i/react-typescript-vite)
