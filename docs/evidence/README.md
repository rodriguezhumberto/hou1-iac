# Historical evidence

These reports describe particular revisions, environments and attempts. They do
not establish current host status. Start with the
[November 24 recovery checkpoint](recovery-acceptance-2026-11-24.md) for the lab
acceptance boundaries, or [production operations](../production-oidc-runbook.md#dated-production-acceptance)
for the separate production record. Use [operating guides](../README.md) for commands.

Maintainers own the concise summaries here; the originating tools own their
receipts. Follow the [documentation policy](../../CONTRIBUTING.md#documentation-and-evidence):
routine checks and temporary handoffs do not need tracked reports. Distinct
failed, corrected and uninterrupted attempts retain their own identities and
limits. Consolidating prose must not rewrite recorded receipt outcomes or hashes.

## Acceptance by topic

| Topic | Reports |
| --- | --- |
| Fresh-host recovery | [Final identity inputs, repeat and reboot](uninterrupted-identity-replay-2026-11-23.md), [first capture and resulting-point restore](standalone-first-capture-2026-11-24.md), [collected-point service restore](collected-point-restore-2026-11-24.md) |
| Failure and access recovery | [Operational failure paths](operational-failure-paths-2026-11-24.md), [identity failure matrix](identity-failure-matrix-2026-11-23.md), [scheduled identity retry](scheduled-identity-outage-2026-11-24.md), [client reconnection](client-reconnection-2026-11-24.md) |
| TLS and monitoring | [Certificate rotation and rollback](tls-lifecycle-2026-11-24.md), [unattended operation](unattended-lab-2026-11-20.md), [alert delivery](lab-alert-delivery-2026-11-20.md), [renewal setup](lab-renewal-2026-11-20.md) |
| Identity and security | [OIDC acceptance](oidc-security-acceptance-2026-11-07.md), [JWKS overlap](jwks-overlap-evidence-2026-11-07.md), [admission](netbird-admission-evidence-2026-11-07.md), [offboarding](operator-offboarding-evidence-2026-11-07.md) |
| Release metadata | [Nginx source versus deployed release](nginx-release-status-2026-11-24.md) |
| Application lifecycle | [Local fixtures and lab compatibility](application-lifecycle-2026-11-17.md) |

## Earlier attempts and supporting checks

- Recovery progression: [normal restore](normal-recovery-2026-11-20.md),
  [publication](publication-2026-11-20.md), [finalization](finalization-2026-11-20.md),
  [prepared inputs and corrected replay](clean-replay-2026-11-20.md),
  [uninterrupted replay](uninterrupted-replay-2026-11-20.md) and
  [corrected identity replay](corrected-identity-replay-2026-11-23.md).
- Backup boundaries: [capture and collection](backup-acceptance-2026-11-18.md),
  [capture coordination](capture-coordination-2026-11-19.md),
  [transfer interruption](backup-transfer-2026-11-19.md),
  [disposable restore](clean-restore-2026-11-19.md) and
  [component recovery](component-recovery-drill-2026-11-10.md).
- Lab acceptance: [existing-host deployment and adoption](isolated-lab-2026-11-17.md),
  [failure matrix](failure-matrix-2026-11-18.md), [fresh bootstrap](lab-bootstrap-2026-11-19.md),
  [quarantined restore](quarantined-recovery-2026-11-19.md),
  [OOM recovery](oom-recovery-2026-11-19.md) and [reduced memory](reduced-memory-2026-11-19.md).
- Earlier fixtures: [homelab](homelab-test-evidence-2026-11-06.md),
  [VPS restore](vps-test-evidence-2026-11-06.md),
  [fresh-host attempts](fresh-host-rehearsal.md),
  [initial security](live-security-evidence-2026-11-06.md),
  [security follow-up](live-security-followup-2026-11-07.md),
  [isolation and failed recovery](monitoring-isolation-evidence-2026-11-06.md) and
  [VPN metrics/alerts](monitoring-vpn-discord-renewal-2026-11-08.md).

JSON receipts alongside the summaries retain detailed assertions and artifact
identities. Production release, recovery, TLS and migration receipts are linked
from their owning guides. Newer lab results do not supersede production evidence.

## Artifact custody

No off-controller destination for retained private evidence has been selected.
Preserve the existing controller copies; survival of that evidence after controller
loss remains unverified. Select a destination, copy the retained evidence securely
and verify recovery before treating this gap as closed.

A controller-local path or hash is a lookup reference, not proof of an independent
retained copy. Keep important private evidence with its event's revisions,
attempt IDs, relative receipt/log paths and hashes. Record the storage destination,
custodian and retention in private operational state; keep actual domains,
identities, credentials and plaintext inputs outside Git.

Keep milestone and incident support while its claim or recovery dependency is
retained. Routine logs follow their storage's stated retention; do not add an
automatic deletion policy as part of documentation cleanup. Release receipts,
resume records, recovery manifests, keys and encrypted points are operational
state with their existing retention requirements. Verify off-controller custody
before retiring the only copy. See [controller recovery](../controller-responsibilities.md#evidence-custody).
