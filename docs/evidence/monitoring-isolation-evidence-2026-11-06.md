# Monitoring and isolation attempts — 2026-11-06

Historical isolated-VPS tests, with a failed recovery and a separate fresh-host
replacement. Base infrastructure was `8db0d2563ce314498a4a4840538fe5a1c720de81`,
application `af9a46b3f3b7a96543481c82979fe4068bc01f4c`, local image
`sha256:8dc72772a33a6ba570d9e5ecd5184001faded60bf254a4fd789cf324600c0c85`.
Gate/controller follow-ups included `41b1a26`, `34ba80f` and candidate `bd16f47`.
The [JSON receipt](monitoring-isolation-2026-11-06.json) retains its own original
implementation ref, timestamps, assertions and private-log hashes; it must not
be treated as a receipt for every later follow-up below.

## Initial controls and failed recovery

- Host probes denied 11 IPv4 and eight IPv6 destinations; seven workload
  namespaces denied production/default egress. Containers without IPv6 routes
  were recorded separately from measured host IPv6 denials.
- The host received its own age identity and filtered application ciphertext;
  it could not decrypt the DNS-capable controller bundle or the earlier backup.
  New-key backup verification and the exact-value host audit were still pending.
- Four controller-side staging certificate renewals passed with a 120-second DNS
  wait after a 20-second attempt failed. Only issued state reached the host;
  staging state and DNS credentials stayed on the controller.
- Authentik, PostgreSQL, application and Nginx drills produced firing/resolved
  receipts at a private loopback receiver. These were consecutive probe samples,
  not elapsed-minute detection guarantees or independent operator notifications.
- The 20:31 UTC NetBird drill fired, but its 150-second recovery job and additional
  240-second management deadline did not restore API/VPN/SSH. No resolution pass
  was recorded. Provider-console start/reload and later flag-edit attempts also
  failed to restore access.

Startup logs showed geolocation initialization exiting on an isolated outbound
HEAD request (`exit=1`, not OOM). Cached databases plus
`server.disableGeoliteUpdate: true` addressed that dependency in code; the failed
live console repair did not establish acceptance. A separate controller fix
retained firing state when host samples were missing, avoiding false resolution.
Initial local checks passed 88 tests with one optional DNS skip; the application
passed 79. These checks did not repair the failed host.

## Separate fresh replacement

The wiped host was rebuilt with infrastructure
`bd16f47b218aac4d1f06ffb2b108bee3cb877fa7` and the same application source.
Its separately verified SSH identity was recorded privately.

Fresh bootstrap, real admin/reader journeys, public staff denial and private peer
access passed. A cold NetBird restart with both caches recovered API/private SSH
in one second. Isolation denied the recorded destinations across the host and
seven workloads, with public SSH closed. A distinct client-ID fault produced
three failed login probes followed by firing/resolved receipts. All four renewal
lineages passed, the new host-recipient backup decrypted off-VPS, and an image
scan found no exact test secret values. Local checks passed 89 infrastructure
tests with one skip and 79 application tests.

## Limits and artifacts

The fresh replacement does not turn the earlier failed drill into a pass.
Address-based isolation covered the recorded targets, not every production alias.
The receiver did not prove external operator notification or controller-loss
heartbeat delivery. Sustained storage load, scheduled offsite retention,
production routing and broader security acceptance were outside these checks.
Use [fixed-fixture procedures](../probes/rehearsal-isolation.md) for test setup and
cleanup, and [security acceptance](oidc-security-acceptance-2026-11-07.md) for the
separate signed-token, restore and rollback results. Private receipts and logs
remain under the original controller fixture state; custody follows the
[evidence retention guidance](README.md#artifact-custody).
