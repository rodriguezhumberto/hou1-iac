# Pre-lab critical-vulnerability review — 2026-11-30

**Not ready for deployment:** the selected Authentik release still reports
26 critical entries. CI vulnerability checks are report-only; a passed check
does not mean that findings were fixed. No findings were suppressed.

The [scan receipt](critical-review-2026-11-30.json) records source baselines,
image identities, counts and report hashes. Counts are report entries, including
repeated dependencies, rather than distinct exploitable CVEs. Trivy 0.76.2,
linux/amd64; local fixtures and registry images only, with no managed-host changes.

| Component | Before: critical | Reviewed result: critical |
| --- | ---: | ---: |
| Application release image | 21 | 0, rebuilt Node 24.22.3/Trixie slim |
| Application Uptime Kuma v1 | 16 | Retired; HOU4 owns monitoring |
| HOU4 six monitoring services | 0 | 0, including existing Grafana plugin mitigation |
| HOU4 Python probe | 2 | 0, Python 3.13/Trixie slim |
| NetBird dashboard | 4 | 0, digest-pinned v2.99.0 |
| Selected Authentik 2025.10.4 | 26 | 26, unresolved |
| Authentik 2026.8.7 candidate | — | 1, unresolved; not selected |
| PostgreSQL 19.0 Alpine | 1 | 1 in gosu; applicability qualified below |

Certbot, NetBird server and infrastructure Nginx defaults have no critical
entries. HOU1 and HOU4 Python requirements also have none. Application package
manifests and image defaults have no critical entries. High/lower findings remain
in the application and several upstream images; this is not a clean security bill.

## Changes and verification

The dashboard passes isolated startup, native Nginx configuration and runtime
OIDC substitution checks. The embedded issuer/server/client contract remains
unchanged; the compatibility probe selects the new dashboard digest. Eight
control-plane, five default-precedence, seven inventory, fifteen independent
ingress and seventeen Compose activation tests passed. Two probe-contract tests
now run through the ordinary unittest entry point.

Uptime Kuma retirement stops/removes only containers matching the selected
application's Compose project, working directory and service, after activation.
It retains volumes and skips bootstrap-only activation. Four retirement tests
passed, including failure and foreign-container protection. All 29 host-recovery
tests passed, covering saved layouts both with and without the retired service.
The saved recovery format is unchanged. Syntax, lint, actionlint, local doc links
and native Renovate extraction of all 43 declarations passed.

The application slim image passed test/production smoke checks for health,
storage recovery, shutdown, CAPTCHA and OIDC login; 129 Node and 15 integration
tests passed before the final builder-base adjustment, followed by a complete
rebuild/smoke and five focused inventory tests. The exact resulting image scans
with zero critical entries. Both stages use the reviewed slim base; native build
tools stay in the builder. Persistent numeric ownership and paths are preserved;
no database migration was needed. The application retains the Kuma volume.

HOU4's probe base change passed four guard/permission/native-rule tests and five
real TLS/PKCE/cookie/role/revocation probe tests inside the new read-only,
unprivileged image without external network access. The completed scan covers
both manifests and all seven images. Grafana's eight unused plugins and plugin
administration remain disabled; files/findings remain visible in image scans.

## Authentik blocker

2025.12.6 still reports 26 critical entries. Upstream's latest release,
[2026.8.7](https://github.com/goauthentik/authentik/releases/tag/version/2026.8.7),
reduces this to one, **CVE-2026-6653 in libxml2**. Its lxml 6.1.1 and xmlsec modules
were executed in the candidate image: both report runtime/compiled libxml 2.9.14.
This is an affected parser, not merely a leftover package record. The image's
Trixie libxml2 package has no fixed version in the current scan.
[Debian's advisory](https://security-tracker.debian.org/tracker/CVE-2026-6653)
assigns lower urgency, but that does not establish non-applicability to this
identity service. XML-related integrations need a specific exposure assessment.

Do not bypass the current branding/version guard for a tag-only update. The new
flow template changes the flow component interface and surrounding UI. A staged
upgrade must adapt the template, follow supported intermediate upgrade/database
steps, and validate actual login, PKCE, roles, revocation, logout and restore.
It must also resolve the XML dependency through a vendor-fixed image or a
reviewed, maintained derived build with matching lxml/xmlsec linkage. The upstream
parser fix is a substantial entity-expansion rewrite; it was not applied as an
unreviewed local backport. Current changes deliberately do not claim to fix
Authentik or qualify a new identity/database combination.

## PostgreSQL qualification and storage gate

The sole critical entry, **CVE-2025-68121 / GO-2026-4337**, targets Go's TLS session
resumption in `/usr/local/bin/gosu`, not PostgreSQL's TLS implementation. The
image declares gosu 1.20. Its upstream `main.go` and `setup-user.go` switch local
UID/GID and exec the selected command; they do not establish TLS sessions. The
advisory requires TLS session resumption with changed CA configuration. This is
assessed as not applicable to that helper's execution path. The raw finding is
retained without suppression; it is not reported as a patched binary.
Sources: [gosu 1.20](https://github.com/tianon/gosu/tree/1.20),
[Go advisory](https://pkg.go.dev/vuln/GO-2026-4337).

A separate deployment blocker surfaced: the selected PostgreSQL 19 image declares
`PGDATA=/var/lib/postgresql/19/docker` and a `/var/lib/postgresql` volume, while
the current Compose template mounts the established host directory at
`/var/lib/postgresql/data` without overriding PGDATA. Before deployment, reconcile
the selected supported database major and persistent layout explicitly. Preserve
the old data and logical dumps; rehearse the major-version restore/migration and
restart persistence. Do not assume a Renovate major bump migrates existing data.
No database files or data-layout settings were changed by this review.

## Evidence and remaining acceptance

Raw reports and logs are under `/var/tmp/stack-critical-audit-23a0LaSs/`:
`hou1-final/`, `hou1-candidates/`, `app-image-final/`, `app-defaults-final/` and
`hou4-final/`. Scratch paths are lookup locations, not durable artifact custody.
The receipt retains sanitized counts and hashes. Earlier failed attempts remain
separate. Fixtures were removed; downloaded images and tools remain cached.

After resolving Authentik and database compatibility/storage, rehearse the
combined private stack: dashboard/CLI login and peer connectivity, application
access, monitoring scrapes/alert delivery, renewal, reboot and restore. These
local results do not establish deployed image selections, host package security,
private override coverage, whole-stack acceptance or deployment authorization.
