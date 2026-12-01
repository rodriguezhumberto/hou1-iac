# NetBird and Authentik compatibility

The pinned components are `netbirdio/netbird-server:0.84.0` and
the digest-pinned `netbirdio/dashboard:v2.100.0`. NetBird's embedded Dex provider remains enabled
and issues dashboard/API tokens at `https://<netbird-host>/oauth2`.

Authentik is an external identity provider registered through
`/api/identity-providers`. Replacing `server.auth.issuer` with Authentik is not
the supported combined-server configuration. The [legacy cutover helper](archive/netbird-authentik-cutover.md)
conflicts with this contract.

## Validation

Native tests cover the dashboard startup, Nginx configuration and runtime OIDC
inputs, client enrollment flag parsing, and reopening a disposable 0.82.0 server
database with 0.84.0. These checks do not replace the full login/peer rehearsal
below. Historical acceptance and vulnerability scans apply only to their
recorded image digests.

The [isolated compatibility probe](probes/netbird-oidc-spike.md) covers pinned
images, discovery/JWKS, PKCE initiation and API access. Full validation also
requires dashboard and CLI login/logout, rejected replay/invalid tokens,
gRPC and WebSocket behavior, peer connectivity and recovery. Optional probe
attempts do not establish all of these properties.

The 0.84.0 compatibility update keeps the embedded issuer and external Authentik
provider contract. Before production use, run the isolated probe and full lab
acceptance for this pair; a failed check must stop the release. Production uses the [release runbook](production-oidc-runbook.md),
not the spike or legacy cutover sequence.

## Upgrade coordination

0.84.0 removes several global CLI flags. Enrollment uses explicit flags after
`netbird up`; daemon configuration belongs on `netbird service run`. Audit private
service/environment overrides before changing existing peers. VNC and peer
authentication remain opt-in; this update does not enable either feature.

HOU4 and the dedicated controller/renewal peers have independent pins. Keep them
on their reviewed release during a staged rollout; update their pins and prove
private SSH, DNS, relay traffic and reboot recovery before accepting the new pair.
0.83/0.84 migrate peer status storage and hardware metadata automatically. Take a
verified backup before upgrading; rollback restores the matching old database and
images, rather than running 0.82.0 against an upgraded database. Recovery continues
to accept saved 0.82.0 points without relabeling their images, and clears saved
connection holders in the new liveness table before starting restored servers.
The legacy direct-issuer cutover remains frozen at 0.82.0 and is not an upgrade path.
