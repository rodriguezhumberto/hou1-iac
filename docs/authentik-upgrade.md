# Authentik and PostgreSQL migration

Run only against an explicitly selected environment using its private inventory.
Code changes do not authorize deployment. The new ordinary deployment guard
refuses a release-series/database-major jump before replacing runtime files.

## Supported sequence and prerequisites

The reviewed sequence is `2025.10.4 → 2025.12.6 → 2026.2.7 → 2026.5.9 → 2026.8.7`.
Every image and PostgreSQL 18.7 Alpine are digest-pinned in
[`upgrade-releases.json`](../ansible/playbooks/roles/authentik/files/upgrade-releases.json).
Sources already on an intermediate series start at its reviewed patch.
The release manifest owns transitional image pins; the rehearsal entry point
owns its PostgreSQL 16 source fixture pin. These deliberate historical inputs
are reviewed manually, rather than updated independently by Renovate.
Newer source patches require refreshing the manifest; sources outside the sequence
are refused. This follows upstream's [sequential upgrade policy](https://docs.goauthentik.io/docs/install-config/upgrade/).

PostgreSQL sources 14–18 can be logically restored into 18. A running PostgreSQL
19 source is refused: dump/restore into 18 would be a downgrade and needs separate
compatibility analysis. Inspect the actual running image and `SHOW server_version`
privately. The helper verifies that the running source uses the declared host
`postgres` directory as PGDATA; anonymous volumes, unexpected paths, mismatched
images or unhealthy services fail before stopping anything. Do not delete an
anonymous volume: recover its selected database into protected storage first.

Before the window:

1. Verify an owner-encrypted off-host recovery point and compatible restore.
   Keep the prior repository revision and image digests available.
2. Allocate space for the existing database, a new PostgreSQL cluster, a logical
   dump, persistent-file copies and intermediate images. Preserve the working
   rollback source until acceptance is complete.
3. Suspend concurrent deployment, backup capture, identity reconciliation,
   renewal/recovery drills and manual administration for the selected environment.
   The helper lock coordinates its own invocations only.
4. Confirm unique group names; 2025.12 adds a database uniqueness constraint.
   Review direct user permissions and group inheritance under 2025.12 RBAC.
   Custom expressions must use the new `user.groups` interface. The normal
   bootstrap keeps authorization and post-logout redirect allowlists separately
   typed and strictly matched; existing front/back-channel logout settings remain. Outposts or extra
   Compose services require a separate coordinated plan and are refused here.
5. Expect downtime and failed new logins. Preserve independent VPN/private SSH
   recovery access. Do not expose a migration candidate publicly.

## Repeat the local rehearsal

The explicit `make identity-upgrade-rehearsal REPORT_DIR=/var/tmp/new-fixture`
entry point creates synthetic users/clients and disposable Docker-internal
networks, publishes no service ports, and uses no private inputs. It requires
root for numeric bind-directory ownership, the configured Python environment,
Docker, Node, Chromium and the pinned Playwright checker (`PLAYWRIGHT_MODULE`,
`CHROMIUM_BIN`). Preserve these environment variables when invoking through sudo.
The script owns the new root-only report directory and never reuses it.

It checks browser login, PKCE, signed OIDC role claims, code replay rejection,
strict logout redirects and access-token revocation,
unchanged subjects/keys after migration, database restart persistence and cold
rollback. Fixture containers and networks are removed; private synthetic SQL,
passwords, certificates and failure evidence remain in the report directory.
The Google control uses a synthetic local OIDC discovery/JWKS stand-in; no real
Google login is attempted. It is deliberately separate from the ordinary short
test suite and live playbooks.

## Migrate into isolated storage

```bash
cd ansible
ansible-playbook -i /private/test/inventory.yml playbooks/authentik-upgrade.yml \
  -e target_hosts=hou1_test -e deploy_environment=test \
  -e authentik_upgrade_id=identity-upgrade-01
```

The helper verifies disk headroom, locks rollback to the actual source image
digests, pulls images, stops both identity writers, freezes persistent files,
exports SQL using the source PostgreSQL tools and records an identity snapshot.
It stops PostgreSQL, moves the original database into the private attempt
folder, creates a fresh cluster at the established host path, and restores with
`pg_restore --exit-on-error --single-transaction`. It then starts each Authentik
release in order, checking health and existing users, active flags, passwords,
groups, applications, provider settings and OIDC signing keys at each step.
JWKS comparisons use key IDs and public-key bytes, not serialized JSON metadata.
Only the system's automatically rotated internal JWT certificate is excluded;
any certificate assigned to an OIDC provider is still checked.

The server/worker use only the internal backend during migration. Media remains
at the existing host path, mounted at `/data/media` for 2025.12 and later. Updated
branding uses the native `slug` executor interface and named source controls.
It includes trusted CSS/JavaScript from template-owned files and obtains logo
URLs through Authentik's signed file service. Template include changes also
restart the server to clear cached templates.
The helper does not replace runtime credentials or apply identity bootstrap.
Success records `verified-isolated`, with `published: false`, in the root-only
`<authentik_data_root>/upgrades/<id>/state.json`. It does not reconnect ingress.

## Validate and publish separately

Inspect the private receipt and service logs. Complete browser login, both OIDC
clients, stable subjects and role claims, signature/JWKS validation, replay denial,
logout/revocation, local recovery access and media checks on the isolated target.
Restart PostgreSQL and prove data remains at the declared host mount. Rehearse
cold rollback before using existing private data.

Then use the normal `authentik.yml` playbook at this same revision to render the
final network/branding/proxy settings, reconcile identity inputs and publish
through the existing ingress. This is a separate operator action after acceptance.
Run the full stack's application, VPN, monitoring, renewal, reboot and restore
checks and capture a new encrypted recovery point. Retain source data until this
acceptance is complete; no migration cleanup runs automatically.

The newest reviewed Authentik image still reports CVE-2026-6653 in libxml2. This
migration does not claim to patch that upstream parser. Keep the vulnerability
visible and resolve it through a vendor-fixed image or a reviewed maintained
build before asserting that all critical findings are addressed.

## Failure and rollback

A caught failure stops the candidate, restores the original database directory,
persistent files and Compose model, and starts the compatible source. Diagnostics
remain in the private attempt folder. Failed target files are retained separately;
no database/volume deletion is used. Confirm `rolled-back` and source health.
A killed process, host restart or disk failure may interrupt recovery: preserve
all attempt files and explicitly invoke rollback after inspecting them.

```bash
ansible-playbook -i /private/test/inventory.yml playbooks/authentik-upgrade.yml \
  -e target_hosts=hou1_test -e deploy_environment=test \
  -e authentik_upgrade_id=identity-upgrade-01 -e authentik_upgrade_action=rollback
```

The helper refuses a verified candidate after normal deployment has reattached
ingress; recover a reviewed point and reconcile later writes instead.

Never reuse an attempt id, overwrite an original database, or simply change the
image tag back against migrated data. See [backup and restore](authentik-backup-restore.md)
for revocation reconciliation and off-host recovery.
