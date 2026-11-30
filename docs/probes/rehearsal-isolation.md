# Fixed-fixture isolation and alert drills

These older rehearsal tools use a fixed test fixture. They are separate from
[managed lab bootstrap](lab-bootstrap.md) and [environment-bound monitoring](../environment-monitoring.md).
Review the fixture's domains, containers, paths and
[verified SSH targets](rehearsal-targets.md) before use; never target production.
Use the [dated monitoring/isolation report](../evidence/monitoring-isolation-evidence-2026-11-06.md)
for measured results and failures.

## Isolation prerequisites

`ansible/playbooks/rehearsal-gates.yml` owns only its marked test nftables table,
not UFW, Docker or NetBird rules. Declare production IPv4/IPv6 destinations,
production VPN prefix, protected test addresses, local networks and explicit
package/image update destinations in private inventory. Known production denials
precede established/local exceptions; postrouting guards prevent VPN forwarding
rules from bypassing them. This is address-based isolation, not a hostname proxy.

Prepare the separate host age identity, application-only ciphertext, issued
certificate seeds and both nonempty geolocation databases before isolation.
`scripts/prepare-rehearsal-host-secrets.py --controller-dir <private-directory>`
requires matching `targets.json` and `management.yml`. Preserve old recovery keys
while their encrypted archives remain retained. DNS-capable controller identities
must not be installed on the test host.

For controller-managed isolated TLS, `server.disableGeoliteUpdate: true` uses
cached `GeoLite2-City_*.mmdb` and `geonames_*.db`; missing caches fail before
firewall changes. This does not prove automatic cache refresh. Seed only a fresh
control plane through `rehearsal-seeds.yml`; restored identity databases use the
separate recovery procedure. Prove fresh VPN SSH before removing bootstrap access.

Opt-in `rehearsal_google_oauth_enabled` permits only the discovered Authentik
server's Google HTTPS destinations. The refresh timer runs every 60 seconds;
sets expire after 300 seconds. The marked container hosts entries grant no
access by themselves. Non-global/production-overlapping answers fail closed.
Disabling the option reconciles away its exceptions and marked hosts entries.

Use [identity admission](../authentik-bootstrap.md#google-admission-and-staffvpn-assignments)
for encrypted configuration fields, test fixtures and staff/VPN assignments.
To restore manual approval, read account settings, change only
`extra.user_approval_required` to `true`, write and verify them. Keep the Authentik
allowlist gate; existing approved users are not retroactively changed. Removing
an allowlist entry does not revoke sessions or peers; use [offboarding](../operator-offboarding.md).

## Controller monitor and drills

`install-rehearsal-monitor.py --config <private-monitor.json> --enable` installs
fixed-fixture monitor/TLS programs outside the checkout. Keep configuration,
scoped credentials and pinned SSH state private; user timers need lingering.
Monitor and TLS jobs require their own declared inputs. The private loopback
receiver proves receipt off the test VPS, not independent operator notification
or a heartbeat surviving controller loss.

The monitor checks service readiness, TLS expiry, capacity, isolation and real
admin/reader login. Ordinary rules need two failed samples, login three and
isolation/secret/DNS-coverage one. A durable outbox retries delivery. Sampling
waits 60 seconds after each cycle: consecutive manual samples do not prove an
elapsed-minute detection guarantee. Host probes expose status fields only;
credentials, cookies and tokens must not enter logs or alert payloads.

Run mutating drills sequentially from a healthy baseline, with the automatic
monitor timer stopped during deliberate faults:

```text
scripts/rehearsal-isolation-drill.py --config <private-monitor.json>
scripts/rehearsal-alert-drills.py --config <private-monitor.json>
scripts/rehearsal-staff-login-drill.py --config <private-monitor.json>
```

Arm host-local recovery before stopping services; Nginx or NetBird loss can sever
VPN/SSH. Verify firing, cleanup and resolved events separately. The login drill
changes only the test client ID while app/IdP/Nginx stay healthy. Remove temporary
RPC helpers and recovery jobs, repeat healthy login/isolation checks and restore
the monitor timer. Preserve failed recovery separately from corrected attempts.
Use [controller TLS](../controller-tls.md) for maintained renewal and delivery;
staging certificates and DNS credentials must never be installed on the host.
