# AquaIntel cloud deployment report

**Public status:** Vercel and Render are live. Faculty sign-in, 19 module pages, 20 authenticated reads, simulated telemetry, and cloud inference with Grad-CAM passed verification. No paid resource has been purchased for this deployment.

- [Vercel frontend](https://aquaintel-sigma.vercel.app/)
- [Render backend readiness](https://aquaintel-academic-api.onrender.com/ready)
- Deployment commit `4f9ced3`

## Prepared hosting

- GitHub deployment branch `codex/aquaintel-cloud-demo`, based on `6de896a`.
- Vercel Vite frontend and SPA rewrite with environment-configured API and secure WebSocket destinations.
- Render Docker backend using a single CPU worker, free plan configuration, readiness probe, structured logs and managed PostgreSQL on a separate database. No public broker or device connection.
- Verified frozen ResNet-18, independent test accuracy **81.54%**, with confidence abstention and Grad-CAM. The numerical pipeline is the original synthetic-data research baseline. Combined output is a rule-based advisory. V2 remains experimental and is excluded from the deployment image.

## Measured locally

- Fresh PostgreSQL 16 database reached Alembic head after correcting PostgreSQL boolean defaults and adding a migration for six operational fields. The full hosted smoke also passed on the migrated database.
- A separate fresh PostgreSQL database passed hosted initialization and idempotent restart with one faculty viewer, one farm, and ten simulated ponds.
- Hosted smoke verified 19 authenticated read endpoints, Grad-CAM image upload, combined disease intelligence, an allowed WebSocket origin, and rejection of actuator and model-promotion requests.
- Hosted startup with the application already imported took **0.412 s** on this Mac. The subsequent image and combined API requests took **0.091 s** and **0.104 s** respectively in the local smoke run. This was not a Render cold start.
- The integrated local PostgreSQL and CPU inference smoke peaked at **705.0 MiB process RSS** on the migrated database. Render's free web instance has a **512 MB** memory allowance. These measurements come from different platforms and do not establish the Render peak. Full cloud inference requires a measured provider test before sign-off.
- The Vercel configuration built successfully locally. The existing local demo stays available as the fallback.

## Remaining deployment checks

The frontend QR code was generated and decoded back to the verified Vercel URL. The browser file picker, individual write controls, cloud peak memory, and native mobile device workflows remain unverified. See the [live test report](AQUAINTEL_LIVE_WEBSITE_TEST_REPORT.md) for the verified workflows.

[Render free plan limits](https://render.com/docs/free) · [Render web service resources](https://render.com/articles/from-side-project-to-production-scaling-your-first-app)
