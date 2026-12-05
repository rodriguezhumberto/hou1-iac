# Operations controller recovery

The controller runs deployment coordination, certificate renewal and identity
admission. HOU1 runs application services and local capture. HOU4 runs monitoring
and encrypted collection. When the controller is down, check certificate expiry
and scheduled reconciliation freshness. Preserve independent console access and
owner-held recovery material.

## Controller replacement

1. Inventory active and enabled jobs, private input references, root launchers,
   SSH authentication, peer identities and pinned tool installations for both
   environments. Retain a complete owner-decryptable copy outside the controller
   and both managed hosts.
2. Install the reviewed automation on the replacement with durable tool and
   checkout paths, scoped keys and user-manager lingering. Recreate private path
   bindings. Confirm unattended access after reboot.
3. Quiesce and drain each transferred job on the old controller. Its file locks
   apply to that host. Run only one writer per responsibility and use distinct
   peer identities until the old peer is disconnected. Keep independent console
   access and a single-writer rollback procedure.
4. Verify managed SSH, TLS issuance and changed-certificate rollback, scheduled
   admission, backup collection and offline verification. Reboot the replacement
   and confirm the jobs resume. Retire old access after acceptance.

The [controller artifact audit](evidence/client-reconnection-2026-11-24.md)
records the available recovery material. Controller replacement has its own
acceptance even when the managed hosts have already been recovered.
