# Authentik backup and restore

## Current recovery path

With `hou1_backup_enabled: true`, the [unified backup protocol](hou4-backup-protocol.md)
replaces the standalone Authentik cron. HOU4 collects the owner-encrypted recovery
set with seven daily/four weekly retention. Use
[production replacement recovery](production-host-recovery.md) for a lost node or
the [test-only component drill](probes/reproducible-recovery-drill.md) for isolated checks.

The authoritative database copy is a logical PostgreSQL dump. A live PGDATA
copy is unsafe and is not part of either backup implementation. Keep signing
keys, clients, configuration and media with the database, and reconcile later
revocations before publishing restored services.

## Legacy standalone archives

`backup.sh`, `restore.sh` and `restore-drill.sh` remain installed for older
component archives. Their cron runs only while unified backup is disabled.
Configured local/off-host directories and 30-day retention belong to that legacy
path, not the active HOU4 collection schedule.

The legacy archive contains SQL, media/templates/certs/config, Compose/runtime
files and SOPS ciphertext. Its job writes success only after authenticated
decryption/tar validation and off-host file installation; failure writes a marker.
It requires a matching decryption identity, unlike owner-only unified capture,
which encrypts on HOU1 without the offline owner's private key.

Only restore a selected verified archive into clean component storage with its
compatible revision and protected recovery identity. Never merge it into a live
database or count its success marker as proof of a unified recovery point.
Historical component-drill results do not prove replacement-controller recovery
or uninterrupted production automation.

## Before an identity or database migration

Use the [explicit upgrade procedure](authentik-upgrade.md). Keep a verified,
owner-encrypted off-host recovery point, the prior source revision and exact
image digests. The migration keeps the original database directory and a frozen
copy of media/templates/certificates/config. It also writes a private logical
dump and state receipt under `<authentik_data_root>/upgrades/<id>`; these contain
sensitive identity material and are not substitutes for an encrypted off-host
backup. The migration directory is root-only, has no automatic retention, and
must not be pasted into issues or CI logs.

Authentik does not support schema downgrades. Rollback restores the original
PostgreSQL files with their original image, the prior Compose model and persistent
files; it never starts an old Authentik image against the migrated database.
Once upgraded identities have been republished and accepted writes, rollback to
the frozen source can lose those writes or undo revocations. Reconcile them from
protected records before publishing a restored service. A normal component
restore uses the selected backup's compatible versions, not the current defaults.

Recovery preparation preserves either saved media mount (`/media` or
`/data/media`) and sets PostgreSQL's data directory explicitly for a fresh
component restore. Both recovery runners derive Authentik proxy trust from the
actual replacement network before starting identity services; saved host-network
CIDRs are not reused. The shared recovery helper owns that transformation.
The component drill also verifies that its selected live image matches the
saved Authentik release/digest, preventing an old dump from silently skipping
required schema upgrades. Existing archive and recovery-point formats are unchanged.
