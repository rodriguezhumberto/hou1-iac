# Identity/database migration acceptance — 2026-11-30

Local linux/amd64 fixtures based on `ec42378`; no managed hosts, private inventory,
real accounts or public service ports. [Receipt](authentik-postgres-upgrade-2026-11-30.json)
retains image selections, sanitized results, source/report hashes and limitations.
This validates migration mechanics, not whole-stack or deployment acceptance.

## Verified behavior

A seeded Authentik 2025.10.4/PostgreSQL 16.16 database was exported with source
`pg_dump` and restored into PostgreSQL 18.7 with transactional, error-stopping
`pg_restore`. All five pinned Authentik releases passed health and identity checks:
2025.10.4, 2025.12.6, 2026.2.7, 2026.5.9 and 2026.8.7. Existing users, passwords,
active/superuser flags, effective permissions, memberships, groups, applications,
OAuth clients/callbacks and signing certificate/key material remained intact.
Only the automatically rotated internal service JWT certificate is qualified;
keys assigned to OAuth clients are always checked.

The corrected target acceptance completed real browser login for both application
and VPN clients, PKCE/token exchange, signed role claims, JWKS verification and
code-replay rejection. Unregistered post-logout destinations returned 400;
registered destinations entered invalidation. Revoked access tokens were rejected
by userinfo. The branded native form, signed logo, Google control and local-login
fallback worked, with real controls contained at 360/1280 px. Synthetic local
OIDC discovery/JWKS stood in for Google; no Google account exchange was attempted.

After PostgreSQL restart, both clients passed again. Cold rollback then restored
the original PostgreSQL 16 directory, source image digests, Compose and persistent
files. Both source clients logged in successfully, preserving subjects, groups,
audiences, issuers and canonical public key IDs/bytes compared with the upgraded
target. The original before receipt hashed raw JWKS JSON; later comparisons use
canonical public keys to avoid mistaking vendor metadata changes for key rotation.
Independent migration snapshots also preserve certificate/private-key hashes.

168 focused Python tests passed across migration safety, branding, bootstrap,
offboarding, Compose, backup and recovery. Syntax, lint, actionlint and local doc
links passed. The presentation browser passed four viewport widths. Strict
Renovate 45.4.0 validation, 43-declaration native extraction and four native release
rule tests passed. Recovery checks cover legacy/new media mounts, explicit
PGDATA, actual replacement-network proxy trust and refusal to restore an old
identity dump under a newer live release. No real replacement host was restored.

## Attempts and retained limits

Earlier attempts remain separate. Conservative snapshot checks initially stopped
on internal certificate rotation, the legacy group relation and changed redirect
object representations; source rollback restored health. The complete release
chain subsequently passed. Initial target acceptance then exposed offline Google
discovery and the signed-file storage boundary. The corrected acceptance uses a
local discovery stand-in, trusted inline template includes and signed logo URLs.
Its complete receipt is separate from the retained failed attempt summary.

Reproduce with the [upgrade runbook](../authentik-upgrade.md), including the explicit
`make identity-upgrade-rehearsal` entry point. Private raw artifacts remain under
`/var/tmp/authentik-postgres-upgrade/`, principally `rehearsal-final-03/`; these are
lookup paths, not durable artifact custody. Disposable containers and networks
were removed; caches and private synthetic data/evidence remain locally.

## Security and deployment gate

The final Trivy 0.76.2 scan completed both Python manifests and six image defaults.
Authentik 2026.8.7 still has **CVE-2026-6653 in libxml2**, with no fixed selected
vendor package. PostgreSQL 18.7 retains CVE-2025-68121 in gosu; its local UID-switching
execution does not use TLS session resumption. Both raw findings remain visible,
with no suppressions. Other defaults/manifests have no critical entries; high and
lower findings remain. CI vulnerability reporting is not a severity release gate.

The parser finding remains unresolved. Before deployment, resolve or explicitly
qualify that exposure, verify an encrypted off-host recovery point, determine the
actual source PostgreSQL major (19 is refused), and rehearse the private combined
stack's HTTPS/proxy behavior, real Google login, VPN peers, Grafana, alerts,
renewal, reboot and recovery. Authentik schema downgrade is never a rollback path.
