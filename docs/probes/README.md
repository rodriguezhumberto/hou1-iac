# Probes and drills

Commands run from the repository root. Executable programs remain in `scripts/`
and their owning Ansible roles; this folder holds their procedures.
The isolated HOU1/HOU4 lab's results are summarized in the
[November 24 checkpoint](../evidence/recovery-acceptance-2026-11-24.md).
Some fixed-fixture tools retain older aliases enforced by their code; check their
targets before use. See
[environment targeting](../development.md#environment-targeting).
Direct-SSH tools require [explicit destinations and host-key pins](rehearsal-targets.md).

| Procedure | Scope |
| --- | --- |
| [Backup transfer interruption](backup-transfer.md) | Guarded live transport failure, automatic retry and offline verification |
| [Synthetic staff login](staff-login-probe.md) | Optional environment-bound monitoring deployed through HOU1 and HOU4 |
| [NetBird compatibility spike](netbird-oidc-spike.md) | Isolated external-provider checks and manual protocol acceptance |
| [Live OIDC security suite](live-security-tests.md) | Mutating tests bound to the fixed isolated VPS fixture; never production |
| [Component recovery drill](reproducible-recovery-drill.md) | Restore into separate containers on an isolated test host |
| [Fixed-fixture isolation and alerts](rehearsal-isolation.md) | Legacy fixture setup, recovery timers and alert-drill limits |
| [Fresh lab bootstrap](lab-bootstrap.md) | New isolated identity/application state from frozen inputs |
| [Same-address replacement](lab-peer-handoff.md) | Fence, restore, publish and roll back a lab replacement |
| [Clean test-host recovery](clean-host-recovery.md) | Replace HOU1's test OS; retain HOU4 and its backups |

For production replacement use [production recovery](../production-host-recovery.md).
Record results in [evidence](../evidence/README.md), including failures and cleanup.
