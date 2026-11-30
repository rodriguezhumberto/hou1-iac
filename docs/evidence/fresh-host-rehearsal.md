# Fresh-host attempts — 2026-11-08–09

Historical isolated-VPS results. These attempts created new application, identity
and VPN state; they did not restore production. Use [fresh lab bootstrap](../probes/lab-bootstrap.md)
for current procedures. Receipts retain exact revisions, hashes and per-phase results.

## November 8 acceptance and handoff

The [entry-point receipt](fresh-host-entrypoint-2026-11-08.json) records
infrastructure `a0233db`, application `77ae9ae`, and the separate bootstrap/cleanup
follow-up refs. The [preparation receipt](fresh-host-preparation-2026-11-08.json)
records the earlier input and secret-boundary checks; preparation alone is not
deployment acceptance.

- Full bootstrap, private SSH hardening, monitoring and isolation passed. The
  retained monitoring host re-enrolled; public SSH, metrics and staff/admin routes
  were denied while public site/control-plane/discovery checks passed.
- Admin/reader login, reader-write denial, replay/logout, 19 signed-claim cases,
  eight callbacks, three rotation logins and four session cases passed. Original
  provider/key/ingress were restored and temporary fault material removed.
- The owner confirmed Google login, personal SSH and local decryption. Admission
  then reconciled the previously waiting staff assignment. Application privileges
  did not grant the NetBird administrative role.
- Production/default-deny checks passed on the host and seven workloads. Google
  discovery/JWKS TLS checks passed. Discord counters increased without delivery
  failures; message display at the destination was not independently confirmed.
- Reboot recovered VPN-only SSH, services and isolation without fallback SSH or
  alert silence. A brief post-boot I/O threshold failure recovered without
  changing the threshold. Temporary deployment keys/grants and plaintext seeds
  were removed; ongoing job keys and operator recovery material were preserved.

Backups, clean-host restore and manual content seeding were deferred in this run.
Ongoing job SSH still had privileged sudo: key retirement did not prove complete
controller isolation. Rotation logins did not replace real-time JWKS overlap/cache
acceptance. These historical limits do not describe current host status.

## November 9 stopped attempts

All four attempts used application `c3b51ec`; each stopped separately without
resuming deployment on the failed host. The monitoring host was preserved and
alerts were not silenced. None establishes successful fresh-host acceptance.

| Infrastructure | Failure and cleanup | Receipt |
| --- | --- | --- |
| `58520a4` | NetBird treated seeded geolocation caches as existing account state and refused initialization | [Attempt 1](fresh-host-stopped-2026-11-09.json) |
| `5cb8318` | Authentik bootstrap failed after reading default objects; asynchronous readiness was suspected, not proven. The generated private bootstrap manifest was removed. | [Attempt 2](fresh-host-authentik-stopped-2026-11-09.json) |
| `46aff11` | Monitoring correctly refused to proceed before companion re-enrollment. Google login succeeded but device admission was still pending. | [Attempt 3](fresh-host-monitoring-stopped-2026-11-09.json) |
| `566d812` | Preparation timed out waiting for the provider cloud-init package lock. No lock removal or package-job termination was attempted. | [Attempt 4](fresh-host-package-lock-stopped-2026-11-09.json) |

The later local cache, readiness, sequencing and cloud-init fixes were not live
passes of these stopped attempts. Supporting private log hashes and cleanup
assertions remain in the original receipts; subsequent acceptance has its own refs.
