# Deploying CI-built application images

Publish manually from tested application `main`, then deploy explicitly through
Ansible. Publication does not deploy. Supply the workflow's `image-release.json`
receipt and matching private inputs:

```yaml
application_image_reference: ghcr.io/OWNER/APP@sha256:<64-hex-digest>
application_image_revision: <40-hex-source-commit>
deploy_ref: <same-40-hex-source-commit>
application_image_registry_secret_source: /private/ghcr-pull.enc.json
application_image_registry_age_key_file: /private/scoped-deployment.agekey
```

For isolated rehearsals, `rehearsal_staff_ref` must also equal that revision.
Keep source, receipt and runtime configuration compatible. Ansible checks image
architecture, source repository/revision, unprivileged runtime user and offboarding
schema before deployment. It retains the matching source for Compose/Nginx and
optional static content, replaces the build definition, then runs Compose with
`--no-build`. `application-image.json` beside Compose records the result.

## Production provenance

Supply the decoded CI `image-provenance.json` object as
`application_image_provenance` along with the digest and revision from the
same artifact. The OpenBao administrator owns the nonexportable signing key
and its rotation. The HOU1 operator owns the public key ring in trusted
controller inputs, independently of releases and backups:

```yaml
application_image_provenance_keys:
  v1: "<raw base64 Ed25519 public_key from the signer administrator>"
```

The controller verifies the signature offline using OpenSSL 3 before requesting
registry credentials or changing application configuration. It checks the
selected image digest, commit, source repository, platform, and protected
`main` workflow identity. Isolated test deployments can use unsigned lab
receipts or exercise the same verifier by supplying a signed production
candidate. A supplied proof must verify even before enforcement is enabled.

1. Configure and land the protected publisher described under Production
   signing in the application repository's `docs/releases.md`.
   Dispatch it to produce a signed candidate and a distinct signed rollback
   release with a compatible database and configuration.
2. Pin the public keys and run the normal deployment and recovery playbooks
   with this verifier while `application_image_require_provenance` is false.
   Validate the candidate in isolation, rehearse rollback with the second signed
   release, and capture and rehearse restoring a matching encrypted production
   recovery point that carries its signed receipt. Record both immutable release
   identities, trusted key versions and the verified recovery point.
3. After those checks pass, set `application_image_require_provenance: true`
   in trusted production inputs for deployment, rollback, cold-host restore
   and publication. All of those production operations then require a valid
   signature, including publication of a previously staged recovery. Keep
   the setting with the controller policy and public keys, outside individual
   release receipts and recovery archives.

Pass the same key ring to the cold-host recovery and component drill playbooks
when restoring signed points. The controller and recovery hosts need OpenSSL 3.
Keep older public keys for retained signed rollback releases and recovery points.
Admission and recovery verify offline.

## Source and runtime ownership

`app_source_directory` defaults to the sibling `{{ app_directory }}-source`.
Git updates only that checkout and refuses local source changes. `app_directory`
keeps its existing Compose project, `.env`, database, certificates and mount paths.
Ansible renders base Compose there and installs regular `nginx/` and
`landing-page/` assets from the verified revision. `application-source.json`
records the source path, revision and managed asset hashes, including removals.
A private pending record makes interrupted asset installation retryable.

Migration retains the old runtime checkout. It refuses local tracked changes
except the previously generated Compose file; preserve operator edits before
retrying. Later runs refuse edits to managed runtime assets. This keeps source
updates from overwriting configuration or silently discarding local changes.

## Registry credentials

Use dedicated `read:packages` access to the private package, with `GHCR_USERNAME`
and `GHCR_TOKEN` in the controller's SOPS JSON bundle. Keep owner recovery access;
never reuse the CI publishing token or put credentials in inventory, build args
or release receipts. Controller-side decryption feeds a root-only temporary Docker
auth directory on the target. Ordinary failures clean it up. After a killed
controller/process, inspect leftover `hou1-ghcr-*` directories under target `/tmp`
and revoke temporary credentials as appropriate.

The isolated test registry helper pins `ghcr.io` and
`pkg-containers.githubusercontent.com`, opening host-only HTTPS for at most
30 minutes. Production denies still win; workloads gain no egress. An interruption
may leave `/var/lib/hou1-test-registry-access.json` and marked hosts-file entries.
Use the installed helper and receipt token to finish cleanup; firewall entries
expire even if that cleanup is interrupted.

## Updates and rollback

An image-only update may set `webstack_preserve_runtime_environment: true` to keep
an existing regular `.env` unchanged. It cannot initialize a host or apply new
configuration. For an isolated ingress-only run,
`webstack_bootstrap_ingress_only: true` limits the selected services; ordinary
provisioning renders declared configuration.

To roll back, select the previous validated digest, matching source revision
and its matching signed proof when production enforcement is active. Then repeat
deployment and acceptance. Check database compatibility first; code
rollback does not reverse data/schema changes. On a database at care schema 5
or newer, the deployment preflight requires the image's `io.staff-app.care-schema-max`
label to cover the installed version. Use a compatible digest or a paired
encrypted restore. Older images can bypass monthly publication controls, so keep
public availability disabled for a rollback across that boundary. See
[release policy](releases.md).

## Backup and recovery

Capture verifies the stopped app's actual image against its receipt and source.
Backup configuration discovers `application-source.json`, falling back to the
legacy runtime Git checkout. `hou1_backup_app_source_directory` optionally pins
an explicit checkout. Capture refuses a pending source installation.
Recovery archives keep their existing format. Cold restore retains the legacy
checkout layout and moves source on the next application reconciliation.
The encrypted point includes that receipt; contradictions stop capture/recovery.
It excludes registry credentials and the offline owner key. The manifest digest
is portable; local Docker `image_id` values may differ across storage engines.
New signed receipts retain the production provenance in the encrypted point.
Production cold recovery checks it against independently supplied trust keys.
Older unsigned points remain readable for inventory, data recovery and isolated
rehearsal under their existing environment rules. Once production enforcement
is enabled, cold restore and publication require signed points.

Recovery pulls the saved digest and checks runtime labels, never substituting a
build or another image on failure. Digest-backed image locks use `astro-app`
instead of the legacy `node` build-base entry; the other six runtime entries
remain required. Matching source is still needed for host configuration.
Retained source-built points keep their legacy restore path and must not be
relabeled as CI artifacts.

Retain every digest referenced by backups plus current/previous deployments.
Do not prune an untagged image solely because a tag moved. Cold recovery depends
on GHCR and independently recoverable pull access; an offline OCI mirror is not
implemented.

[Existing-node evidence](evidence/ci-image-deployment-2026-11-10.json) records
publication, deployment, migration rollback and 29 isolated recovery checks.
[Clean-host evidence](evidence/hou1-ci-clean-host-recovery-2026-11-10-02.json)
records a digest-backed restore and reboot. That migration rollback used a
pre-CI image. Test rollback between the selected CI release digests before
deployment and record their database compatibility.
See [production recovery status](production-host-recovery.md#dated-production-recovery-result).
