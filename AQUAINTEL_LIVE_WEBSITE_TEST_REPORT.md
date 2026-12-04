# AquaIntel live website test report

## Verified on the public deployment

| Check | Observed result |
| --- | --- |
| [Vercel frontend](https://aquaintel-sigma.vercel.app/) | Academic faculty sign-in page and signed-in dashboard rendered over HTTPS. |
| [Render readiness](https://aquaintel-academic-api.onrender.com/ready) | HTTP 200. PostgreSQL connected with ten seeded demo ponds. |
| Browser sign-in and sign-out | Faculty viewer entered the dashboard. Sign-out returned to the academic sign-in page. |
| Authorization and CORS | Anonymous identity returned HTTP 401. Vercel preflight returned HTTP 200 for the exact origin. |
| UI navigation | All 19 sidebar destinations rendered. |
| Authenticated reads | 20 endpoints returned HTTP 200, including pond detail, climate forecast, device and alert status, settings, MLOps overview, and daily and CSV reports. |
| Telemetry WebSocket | Received a TELEMETRY_UPDATE message with ten simulated ponds over WSS. |
| Computer vision | A public specimen JPEG submitted to the deployed classification API returned HTTP 200, a research prediction and a Grad-CAM image. |
| Combined disease intelligence | The deployed combined API returned HTTP 200 with visual Grad-CAM, numerical environmental disease risk and rule-based advisory. |

The public image tests used the deployed API after faculty authentication. The browser file picker had timed out in the earlier check. The faculty walkthrough tested page navigation and selected workflows. Individual write controls, unsupported hardware operations, native mobile compatibility and cloud peak memory were outside this live pass. The hosted deployment remains simulation-only.

The [presentation QR code](AQUAINTEL_WEBSITE_QR.png) decodes to the Vercel URL.
