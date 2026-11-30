# Recovery acceptance checkpoint — 2026-11-24

This summarizes the linked isolated-lab results through November 24. Each report
retains its tested revisions and limits. This is historical evidence, not current
host status or a deployment instruction. Production recovery and controller
replacement require their own acceptance.

| Area | Recorded result |
| --- | --- |
| Managed deployment and interruption checks | [Identity-aware failure matrix](identity-failure-matrix-2026-11-23.md); managed deployment, identity reconciliation and TLS delivery share capture admission |
| Fresh replacement with final identity inputs | [Uninterrupted restore, publication, unchanged repeat and reboot](uninterrupted-identity-replay-2026-11-23.md), including owner-confirmed Google/staff/VPN/SSH access |
| Standalone backup finalization | [Empty-source first capture, collection and verification](standalone-first-capture-2026-11-24.md), followed by restore of that resulting point |
| Collected-point service restore | [Constrained component drill](collected-point-restore-2026-11-24.md): 187 PostgreSQL tables and 29 application/access checks |
| TLS activation and publication cleanup | [Operational failure paths](operational-failure-paths-2026-11-24.md): three TLS process-death cases and eight native UFW boundaries; Compose service calls were substitutes in the UFW test |
| Offboarding after digest-locked recovery | [Public plan/apply/retry and persistent denial](operational-failure-paths-2026-11-24.md) for Google-source-shaped users and exact reviewed image digests |
| Scheduled identity, TLS and client recovery | [Timer retry](scheduled-identity-outage-2026-11-24.md), [certificate rotation/rollback](tls-lifecycle-2026-11-24.md) and [automatic client reconnection](client-reconnection-2026-11-24.md) |

The final pre-PR checks passed syntax, lint and 668 HOU1 tests without skips.
HOU4 passed 102 tests with 14 optional native monitoring checks skipped. GitHub
validation passed for the tested HOU1 code head; later documentation edits do not
extend live-test scope.

## Limits at this checkpoint

- Independent controller reconstruction, scheduling, reboot and rollback were not
  established. See the [controller procedure](../controller-responsibilities.md)
  and [controller recovery issue](https://github.com/rodriguezhumberto/hou1-iac/issues/77).
- The dated production replacement required corrections. Lab success does not
  establish uninterrupted production recovery; see the
  [production recovery issue](https://github.com/rodriguezhumberto/hou1-iac/issues/78).
- Restore drills covered selected points only. Recurring service-restore drills,
  independent monitoring of monitoring-host loss and an additional storage copy
  remained separate work. Transfer integrity alone is not service restore.
- Targeted offboarding had no existing IdP/staff sessions or owned VPN peers;
  its pass does not replace broader revocation checks.
- Independent ingress remained opt-in; acceptance must match the selected topology.
- Source tags and merged PRs do not update private release inputs, running hosts
  or old recovery points. Use the [release procedure](../releases.md).
