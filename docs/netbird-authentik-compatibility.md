# NetBird and Authentik compatibility

The pinned components are `netbirdio/netbird-server:0.82.0` and
`netbirdio/dashboard:v2.96.0`. NetBird's embedded Dex provider remains enabled
and issues dashboard/API tokens at `https://<netbird-host>/oauth2`.

Authentik is an external identity provider registered through
`/api/identity-providers`. Replacing `server.auth.issuer` with Authentik is not
the supported combined-server configuration. The
[legacy cutover helper](#legacy-cutover-and-rollback) conflicts with this contract.

## Validation

The [isolated compatibility probe](probes/netbird-oidc-spike.md) covers pinned
images, discovery/JWKS, PKCE initiation and API access. Full validation also
requires dashboard and CLI login/logout, rejected replay/invalid tokens,
gRPC and WebSocket behavior, peer connectivity and recovery. Optional probe
attempts do not establish all of these properties.

No NetBird upgrade is approved by the existing compatibility result. A failed
isolated check should identify the unsupported behavior before an upgrade is
proposed separately. Production uses the [release runbook](production-oidc-runbook.md),
not the spike or legacy cutover sequence.

## Legacy cutover and rollback

Do not use `netbird-authentik-cutover.yml` for routine provisioning. Its
`config-authentik.yaml.j2` directly replaces `server.auth.issuer`, conflicting
with the pinned external-provider contract. The helper remains executable;
its compatibility flag and readiness probes do not establish supported SSO.
Do not bypass its guard. [Identity admission](authentik-bootstrap.md#google-admission-and-staffvpn-assignments)
verifies an existing connector; it does not create a missing one.

`authentik-rollback.sh <reviewed-snapshot-path>` restores only `config.yaml` and
`dashboard.env`, then restarts services. It neither imports SQLite nor removes
external-provider registrations. Without an explicit path it selects the newest
cutover directory, which may be wrong for the incident. Preserve live state and
review the exact snapshot before rollback. Use [break-glass guidance](netbird-break-glass.md)
for access incidents and [production recovery](production-host-recovery.md) for
host loss. Retiring these helpers requires a separate code change.
