# Application lifecycle contract

Make application health and recovery portable between Compose and Kubernetes.
Keep orchestration-specific behavior in deployment configuration.

## Contract

- Preserve `/api/health.json` as a basic process/HTTP check. It must remain
  reachable when local storage is unavailable.
- `/api/ready.json` returns 200 when startup is complete and required local
  database/media storage is usable; otherwise it returns 503. Responses disclose no
  paths, credentials, identity settings or raw errors and are never cached.
- Identity, CAPTCHA and notification providers are feature dependencies. Their
  outages must not make the whole application fail readiness.
- Retry unavailable startup storage with bounded delays. Avoid duplicate schema
  initialization and background jobs after recovery.
- On termination, stop admitting work, report unready, drain existing requests
  within a fixed deadline, then close local resources.

## Deployment verification

The application owns startup, storage recovery and request draining. Deployment
configuration owns probes and stop grace. Keep those responsibilities separate
so the same application contract can be used by another orchestrator.
See the application's `docs/application-lifecycle.md` for runtime ownership and
supported launch, and the [dated validation record](evidence/application-lifecycle-2026-11-17.md)
for tested revisions and limits.

For a declared runtime contract, the maintained deployment probe also checks
the resolved Compose readiness healthcheck and stop grace before probing each
running application container. A release without the declaration keeps the
legacy container checks.

## Deployment boundary

New application source needs a matching trusted CI image/receipt before
managed-host deployment. Source release publication does not update the selected
private deployment inputs. Local images must not be relabeled as CI artifacts.

## Kubernetes mapping

Use the basic endpoint for liveness and readiness for traffic admission. A future
startup probe can give initialization a longer budget before liveness enforcement.
Termination handling belongs to the application; probe intervals, grace periods
and traffic routing belong to the deployment platform. Health checks do not
provide automatic repair or uninterrupted availability of a single instance.
