# Clean test-host recovery

For CI-built recovery points, follow the digest and registry requirements in
[Application images](../application-images.md). Source-build instructions below
apply to retained legacy recovery points.

Test replacement recovery uses `restore-test-host.yml`, followed by
`publish-test-recovery.yml`. These entry points recover the selected test point
on fresh Debian 12 at the same HOU1 address. They are not production restore
commands. See [production replacement recovery](../production-host-recovery.md) for
the separate environment-bound entry points. Keep HOU4 and its retained backups
intact.

The [uninterrupted identity replay](../evidence/uninterrupted-identity-replay-2026-11-23.md)
accepted test restore, publication, unchanged repeat and reboot with the final
identity inputs and owner-confirmed external access. The later
[standalone finalization](../evidence/standalone-first-capture-2026-11-24.md)
accepted an empty backup source and service restore of its resulting point.
Earlier failed attempts and continued-host repairs retain their original scope
in [evidence](../evidence/README.md). These lab results do not establish the
separate production acceptance requirements.

Use an isolated replacement VM with reviewed inventory and identities. The
[disposable restore gate](../evidence/clean-restore-2026-11-19.md) verifies the
point and PostgreSQL import without changing either current VM; it does not
release the fresh-VM wipe checkpoint below.
The earlier [quarantined VM run](../evidence/quarantined-recovery-2026-11-19.md)
accepted cold startup and local application/identity behavior on a separate VM,
with peer handoff and companion transport deliberately deferred.
Those exclusions describe that earlier run, not the later full replacement result.
Use the [lab handoff plan](lab-peer-handoff.md) before replacing the active lab.

## Before wiping HOU1

For a separate fresh VM while HOU1 remains active, set
`host_recovery_quarantine: true` and bind its private bootstrap inventory to that
VM's distinct LAN address. The controller source must remain one explicit `/32`;
test restores accept a public or RFC1918 source; production requires a public
source. Normal test restore requires its production-deny and test-address inputs,
or the explicit test-only [provider isolation contract](#provider-isolation).
Run `restore-test-host.yml` with
frozen point/source/image inputs and independent recovery access confirmed.

Quarantine creates every restored Docker network as internal, declares published
ports on loopback and validates actual running network/port bindings. Docker
internal networks may not provide host-loopback forwarding; use the declared
private bridge proxy address for local probes. Saved issuers
resolve to the restored proxy inside Docker. Publication is refused; do not run
the peer handoff against the active HOU1. HOU4 connectivity/firewall exceptions
are unnecessary for local recovery checks and remain a separate decision.
Changing inventory flags cannot promote this copy: publication checks the
retained request and rejects quarantine without stopping its services or
writing a failure marker. A normal handoff requires a fresh restore attempt.

The following wipe/publication checkpoints apply to replacement of the active
host, not to an unpublished quarantined copy.

1. Confirm HOU4 provider-console login independently of NetBird. Restoring
   NetBird's database and keys should reconnect existing peers, but that is a
   recovery check, not a substitute for console access. Leave alerts enabled.
2. Retain an operator-readable encrypted recovery point, its manifest/receipt
   and the separate controller deployment/renewal handoff. A temporary recovery
   recipient may be added alongside the operator recipient. Retain its private
   identity through the authorized restore; retire it after the gate handoff.
   Never upload or install the operator's long-lived private age identity.
3. Verify/extract with `scripts/verify-recovery.py`. Preserve original versus
   re-encrypted ciphertext receipts separately. Use a mode-0700 staging root.
4. Provide a Git bundle with `refs/heads/recovery` at the exact saved staff
   commit. An older deployment bundle may not contain that commit. Obtain the
   missing immutable source before wiping; do not depend on HOU1's checkout.
5. Prepare the seven-entry image lock from verified registry descriptors.
   Digest-backed points require `astro-app` at the saved CI digest plus
   `postgresql`, `authentik-server`, `authentik-worker`, `netbird-server`,
   `dashboard` and `nginx`. Retained source-built points use `node` instead of
   `astro-app`; only those need the saved Node build-base digest and recipe.
   Keep the saved NetBird release and matching client selection. Recovery accepts
   0.82.0 for legacy points and stable releases from 0.84.0 onward. Use the
   verified registry digest for the saved image and preserve the original source.
6. Reconcile account disables, Google admission, group/role grants, peer grants
   and API credentials since the point. Record hashes or reviewed summaries,
   never credentials or allowlist values. Pin the lost HOU1 peer's ID, name and
   declared IP from the selected point. Do not select a peer by desired IP alone.
7. Prepare the fresh inventory, controller source-restricted temporary SSH key,
   operator SSH public key and encrypted controller credentials. Refresh the
   existing bounded package-update address allowlist before the run. Keep DNS
   credentials on the controller. Verify the new SSH server identity after the
   reinstall; establish key authentication before running Ansible.

The controller must finish these checks and explicitly release the wipe
checkpoint. Wipe **HOU1 only**. A failure ends that clean attempt. Preserve its
evidence before fixing the problem; a new clean attempt needs another
operator-confirmed wipe. The operator may instead authorize the troubleshooting
workflow below while keeping the current nodes.

## Provider isolation

For a LAN lab with independent isolation, use `host_recovery_isolation_mode: provider`.
In private recovery inputs set `host_recovery_provider_isolation` with the target
`address`, lowercase `mac`, `policy_sha256` and boolean `verified`. Set
`verified: true` after confirming the applied provider policy for that interface
outside the guest. Reuse the same receipt and owner when resuming. This mode
requires a test inventory and replaces the host-isolation inputs.

## Inputs

Use the new isolated test inventory and its group defaults, with
`node_bootstrap: true`, `ansible_host: <HOU1 public IP>`, `cms_environment: test`,
the existing isolated names/subnet and the verified SSH configuration. Add:

```yaml
host_recovery_id: replacement-YYYYMMDD-01   # new for every attempt
host_recovery_console_confirmed: true     # actual independent HOU4 console
host_recovery_archive: /private/point/recovery.age
host_recovery_manifest: /private/point/manifest.json
host_recovery_identity: /private/point/temporary.agekey
host_recovery_source_bundle: /private/point/staff.bundle
host_recovery_image_lock: /private/point/image-lock.json
host_recovery_evidence_directory: /private/point/evidence
host_recovery_access_reviewed: false      # remains false until reconciliation
host_recovery_lost_peer_id: <pinned lost HOU1 peer ID>
host_recovery_lost_peer_name: <pinned lost HOU1 peer name>
# Optional argv to reconnect the dedicated test controller VPN client after
# enrollment replaces HOU1's key. No shell expansion or credentials in argv.
# host_recovery_management_refresh_argv: [path/to/dedicated-test-client-reconnect]
```

Retain the existing `rehearsal_*`, `netbird_*`, `authentik_*`, operator key,
bootstrap CIDR and unified-backup inputs. No fresh identity seeds are needed.
The restored runtime key path must match the saved test-only age identity.
This workflow supports the original fixed test paths and amd64 images; it
refuses production, an existing installation, existing attempt/evidence IDs,
and nonempty Docker container/image stores.

## Restore, review, publish

After verifying the new SSH key, render the managed inventory and run its
[`inputs` phase](../lab-inventory.md#render-and-inspect) before cold restore.
This checks the receiver's new source-key pin too; private extra-variable files
override inventory values. Update their owning inputs, not generated snapshots.

Run once from the immutable infrastructure revision under review:

```bash
ansible-playbook -i /private/point/inventory.yml \
  ansible/playbooks/restore-test-host.yml --limit YOUR_TEST_HOST
```

The playbook reuses the existing cloud-init wait, package, capacity, user and
Docker preparation. It authenticates the recovery point on the controller,
validates source, endpoints, mounts, certificates and images, and restores saved
configuration. It pulls images from registries. CI-backed points pull and verify
the saved application digest without building; retained legacy points build the
app without cache before placing runtime credentials in the checkout. PostgreSQL imports only
into an empty schema, with TCP query readiness and `ON_ERROR_STOP`.

Backed-up IdP sessions/codes/tokens and staff sessions are cleared while restored
writers are stopped. Authentik policy bootstrap and CMS seeding are never run.
Saved NetBird connection flags are also cleared while its server is stopped:
the backup's `connected` values describe old transport sessions. Peer IDs, keys,
authorization, group membership and last-seen timestamps are preserved. Peers
must reconnect before they can be reported as connected. The later deletion
guard continues to refuse a connected peer.
The saved database/media pair is recovered even when the original CMS was empty.
Nginx and NetBird STUN bind to **loopback only**. UFW alone cannot prevent Docker
from exposing published ports. The initial restore also applies the existing
production egress boundary, with Google exceptions still disabled.

Review the protected `restore-report.json` and any authorization changes before
setting `host_recovery_access_reviewed: true`. A pre-wipe comparison cannot
reconcile changes made after that comparison. Then run once:

```bash
ansible-playbook -i /private/point/inventory.yml \
  ansible/playbooks/publish-test-recovery.yml --limit YOUR_TEST_HOST
```

Initial publication accepts only the expected loopback port baseline. Enrollment then
requires the pinned lost peer to match its ID/name/IP and be disconnected before
deleting that identity. The existing NetBird client role enrolls the replacement
and restores its declared address/group. Before deletion, recovery pins the two
existing metrics/backup source groups only if their policies exactly match the
managed policies, their sole member is the lost peer, and they have no resource
grants. After enrollment, those same groups must be empty or already bound to
the pinned replacement, and their policies must still match before assignment. Group IDs and policies stay intact; ordinary monitoring and
backup roles retain their strict membership checks.
Existing DNS and security roles verify
fresh administrative VPN SSH before retiring public bootstrap access. Existing
rehearsal gates restore persistent isolation and bounded Google egress.

Once isolation is active, package tasks resolve the fixed Debian, Docker and
NetBird repository names **on the target**, pin those same answers in a managed
`/etc/hosts` block, and allow host TCP 80/443 to those addresses for at most
30 minutes. Production denies still take precedence; containers gain no new
forwarding permission. Ansible removes the pins and allowance in `always`,
including when a package task fails. Production and hosts without an active
test policy use ordinary package management.

An interrupted controller can leave a protected lease receipt at
`/var/lib/hou1-test-package-access.json`; firewall entries expire independently.
Before retrying, finish cleanup using that receipt's token and the same policy:
`python3 /usr/local/sbin/hou1-test-package-access POLICY --close-packages TOKEN`.
Do not delete the receipt or hosts block to bypass a live concurrent operation.

After private DNS reconciliation and the VPN SSH firewall rule, a bounded SSH
readiness check waits for the restored VPN path before changing listeners. It polls only recognized transport
errors; authentication, host-key and unexpected errors stop immediately. The
final private SSH check after the listener change remains a single attempt.
SSH rollback also disarms its fallback timer after restoring the old settings.

A retained client can report management connected while caching the lost host's
old peer key at the same VPN address. Reconnect that client to refresh its map;
extending SSH retries cannot fix the stale key. A dedicated test controller may
declare `host_recovery_management_refresh_argv` in its private inventory. The
publication play runs that command after replacement enrollment/group attachment
and private resolver setup, before private SSH verification, and stops if it fails.
The controller's split-DNS checks require the restored resolver to be running.
Do not target an
operator's personal VPN device. Retained HOU4 can use the optional
[independent companion refresh and renewal handoff](../production-host-recovery.md#optional-transport-handoffs);
otherwise reconnect it manually without changing its identity or persistent data.
A successfully published handoff can use the same guarded
[publication resume](../production-host-recovery.md#resume-a-published-peer-handoff)
path; a failed cold restore still requires a fresh host and recovery ID.

For this rehearsal's bare `hou1-vps-admin-test` container, use
`[python3, /absolute/checkout/scripts/reconnect-test-controller.py, --config,
/private/lab/targets.json]` as the refresh argv. Declare and verify its peer in
the [target config](rehearsal-targets.md). The helper restores public DNS before
reconnecting, verifies the declared private records through NetBird DNS, then
pins those records in a managed hosts block while retaining public resolution
for Authentik. This avoids musl racing public DNS fallbacks against private
answers. It preserves unmanaged hosts entries and the original resolver file,
and refuses other management domains or client addresses. Normal OS VPN clients
use their existing split-DNS integration instead.

## Complete the recovery gate

Verify HOU4 reconnects with its retained peer; use its console if re-enrollment
is necessary. Confirm the operator's personal SSH key on both nodes. Update
HOU4's backup source SSH pin through its existing Ansible backup role using the
verified **new** HOU1 host public key. Do not disable host-key verification.
For the managed two-host lab, run the [finalize phase](../deployment-workflow.md#finalize-a-published-restore).
It reconciles the source/storage layout before backup initialization, updates
the receiver and verifies the collected point offline. Reconcile any separately
declared HOU1 exporter through `monitoring.yml`; do not create missing monitoring
grants during recovery. Prove a fresh off-host collection and real Discord
delivery/recovery.

Run the isolated application/session/media/rollback drill against the recovered
services, external Google sign-in, approved/rejected VPN access, public staff
and admin denials, revocation, renewal and reboot/outage checks. Verify recovered
signing/client/emergency-admin material and reconcile later offboarding before
accepting the restored system. Record time and data recovered separately from
provisioning and operator pauses. Record the test acceptance results separately from production promotion.

For the component drill, supply the test fixture passwords associated with the
selected recovery point, from its recovered encrypted application bundle. A
controller's current health-check credentials may belong to another deployment.
The identity phase verifies both supplied passwords against the recovered hashes
without changing them, before attempting OIDC logins. A mismatch needs corrected
private probe inputs, never password resets or fresh identity seeds.

## First error and cleanup

Use one controller invocation per phase and latch any nonzero result before
proceeding. The restore driver also writes `first-error.json` and refuses a
second attempt or completed phase. Script failures stop the restored ingress
and application/IdP/NetBird writers, retaining protected diagnostics. Do not
remove failure markers and resume. Keep the failed host until evidence is saved;
after correction, wait for operator approval of the next clean attempt or
explicit authorization to troubleshoot on the existing hosts.

### Troubleshooting without another wipe

Keep the original failure marker, logs and immutable phase refs. Record each
subsequent invocation in a separate private iteration directory with its actual
revision and result. Never clear a failed recovery marker or rerun the
empty-host restore over installed databases.

For a failure after publication, inspect the existing state and make only the
verified repair needed before rerunning the affected management playbook.
After a successful publication checkpoint, use explicit
[publication resume](../production-host-recovery.md#resume-a-published-peer-handoff)
with the original private handoff plan. It validates the retained replacement
identity and exact group/policy scope before repairing remaining stages. Missing
plans or latched restore/publication errors still stop recovery. Empty groups
alone do not establish ownership or authorize reassignment.
Use the managed lab's `finalize` phase with the verified HOU1 SSH host key.
Outside that workflow, reconcile the normal source/storage layout before
`backups.yml`, then the receiver; maintain separately declared monitoring through
its owning playbook. Existing group membership and policy ownership guards still
apply; do not bypass them to adopt unknown groups.
Preserve the checked repair separately from the automated recovery evidence.

Use these iterations to prove metrics, backup capture/collection, alert delivery,
component restore and reboot behavior. Continue until those downstream checks
pass or another failure needs diagnosis. A further wipe becomes useful when
the remaining question is whether the corrected sequence works from empty
Debian, including retiring the lost peer and reassigning its groups. Passing
downstream checks on a repaired host does not prove that transition or complete
the uninterrupted clean-host gate. Leave HOU4 intact throughout.

The shared preparation role checks resolver attributes before attempting an
immutable-file unlock; an unlock failure is fatal. Existing bounded readiness
polls wait for startup, while SSH rollback and Ansible `always` blocks may run
after a failure to preserve access, diagnostics and plaintext cleanup. Do not
use a callback that exits Ansible immediately and bypasses those cleanup blocks.

For ordinary task failures, Ansible removes controller plaintext staging,
including after evidence-transfer failure. An unreachable host or terminated
controller can bypass Ansible cleanup; remove its private `hou1-host-recovery-*`
staging directory before handoff, retaining encrypted inputs and diagnostics.
Successful restore removes the remote bundle, SQL/payload
staging and source bundle; installed runtime data/secrets remain at their fixed
root-owned application paths. Reports and `private.log` remain under the private
attempt root. Publish only sanitized reports; never publish private logs or
payloads. Retire temporary keys and remove temporary access after successful
operator verification, preserving the encrypted recovery point and receipts.
