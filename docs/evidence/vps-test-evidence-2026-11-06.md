# Isolated VPS acceptance — 2026-11-06

Historical fresh test installation and application-state recovery on Debian 12.
Production and the prior homelab were unchanged. Infrastructure:
`8db0d2563ce314498a4a4840538fe5a1c720de81`; application:
`af9a46b3f3b7a96543481c82979fe4068bc01f4c`; local image:
`sha256:8dc72772a33a6ba570d9e5ecd5184001faded60bf254a4fd789cf324600c0c85`.
The isolated account used `100.91.0.0/16`, NetBird 0.82.0, dashboard v2.96.0,
Authentik 2025.10.4 and PostgreSQL 16.6-alpine. Hostnames, inventories and
verified SSH bindings remain in the private fixture state.

## Results

- Infrastructure suite: 81 passed, 1 skipped (82 total). The skip is the
  controller-only dnsmasq fixture; live VPN DNS queries passed over UDP/TCP.
  Staff suite: 79 passed, zero failures.

- Full `rehearse-vps.yml` run through the test VPN: 231 tasks OK, 11 changed,
  31 skipped, zero failures. The final run used an archive of that exact pushed ref,
  including the test DNS policy repair. Both final staff and NetBird login
  probes passed after this rerun. The bootstrap, NetBird enrollment, access
  hardening, and capacity/firewall runs also completed successfully.
- Capacity: RAM, CPU, disk and free-inode gates passed. The inode check uses the
  free count. The existing I/O check proves that `iostat` can run, not sustained
  storage headroom. Image extraction and initial migrations were slow; disk
  latency/load suitability remains a production gate.
- PostgreSQL has no published host port. Authentik server/worker/database and
  the staff application are healthy with the configured Authentik limits.
- Outside VPN: staff login/API, Authentik admin/API, and NetBird setup return
  403. Spoofing a VPN address in `X-Forwarded-For` still returns 403. The public
  website returns 200. External TCP 22, 5432, 9000, 9090 and 1053 are denied.
- Fresh test VPN SSH succeeds as `dev` with sudo. SSH listens only on
  `100.91.0.10:22`; public/root/password SSH is disabled. The bootstrap recovery
  timer was disarmed only after a fresh private connection passed.
- Both isolated staff users completed authorization-code login. Protected
  reads passed, reader writes returned 403, callback replay was rejected, and
  logout invalidated the prior session cookie.
- Authentik external-provider login through NetBird completed dashboard PKCE
  exchange and rejected code replay. The new federated user was denied pending
  owner approval, then approved as an ordinary user and received API HTTP 200.
  NetBird's issuer remains its own `/oauth2`; no upgrade or direct-issuer swap
  was used.
- Scanning a 551,461,888-byte Docker image export found none of the exact fresh
  test secrets in layers/config/history. `.env` is excluded from image inputs;
  runtime secrets use a root-only environment file. No image was published.
- Authentik encrypted backup `authentik-20261106T114519Z.tar.gz.age` and the
  NetBird encrypted backup `netbird-20261106T120029.tar.gz.age` were copied to
  the controller, checksum-verified and decrypted in memory for validation.
  The Authentik archive uses a logical SQL dump and excludes live PGDATA.
- Authentik recovery: removed containers; retained the original data and
  runtime configuration in root-only quarantine directories; recreated fresh
  directories/configuration/database/containers from the controller copy of
  the encrypted archive. Exact issuer and signing keys matched. Both staff
  login/role/replay/logout probes passed afterward. Duration: 214 seconds.
  Fresh sign-in failed while Authentik was down, while VPN SSH remained usable.
- NetBird recovery: removed the external connector through its API to rehearse
  embedded-only login; stopped Authentik; completed independent local-owner
  PKCE login, saved-PAT API access, and fresh VPN SSH. Restored encrypted
  NetBird state without re-enrolling peers. Peer IDs/IPs and the original
  external connector ID matched. Authentik recovered healthy. Duration: 73
  seconds. The original test data was retained for recovery.

## Scope and supporting artifacts

The mode-0700 controller fixture directory `/var/tmp/hou1-vps-test` retained
inventories, source bundle, scoped ciphertext/keys, logs and encrypted backup
copies. Treat those as private operational state, not ordinary disposable logs.
Use [artifact custody](README.md#artifact-custody) before relocating or pruning them.

Restore used the existing VPS with Docker/age installed; it did not establish
replacement-host or provider-console recovery. `/mnt/offhost-backups` was on the
VPS itself; only controller copies demonstrated off-VPS protection. Scheduled
transfer, offsite retention, sustained storage load and independent alert delivery
were not established. The [monitoring/isolation report](monitoring-isolation-evidence-2026-11-06.md)
records its subsequent failed drill and separate successful replacement. Those
results must not be combined into an uninterrupted pass. See the
[security report](live-security-evidence-2026-11-06.md) for its distinct scope.
Use [fresh lab bootstrap](../probes/lab-bootstrap.md) for current instructions.
