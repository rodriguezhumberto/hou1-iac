# Development map

Use [CONTRIBUTING.md](../CONTRIBUTING.md) for setup and local checks.
The [cleanup plan](cleanup-plan.md) records the work order and design choices.

## Supported entry points

| Operation | Entry point | Current procedure |
| --- | --- | --- |
| Update the app and host configuration | `ansible/playbooks/hou1.yml` | [Production runbook](production-oidc-runbook.md) |
| Coordinate existing HOU1/HOU4 test hosts | `scripts/deploy-lab.py` | [Managed lab workflow](deployment-workflow.md) |
| Finalize a published lab restore and verify off-host recovery | `scripts/deploy-lab.py --phase finalize` | [Finalization](deployment-workflow.md#finalize-a-published-restore) |
| Check lab release, identity and backup inputs locally | `scripts/deploy-lab.py --phase inputs` | [Input contracts](lab-inputs.md) |
| Generate private inventories and verify managed access | `scripts/prepare-lab.py` | [Inventory generation](lab-inventory.md) |
| Bootstrap empty isolated VMs from frozen inputs | Existing rehearsal and host playbooks | [Fresh lab bootstrap](probes/lab-bootstrap.md) |
| Run commands through isolated bootstrap or VPN transport | `scripts/lab-network.py` | [Controller transport](deployment-workflow.md#isolated-controller-transport) |
| Prepare isolated host/container DNS | `ansible/playbooks/lab-dns.yml` | [Lab DNS](lab-dns.md) |
| Initialize public ingress and VPN control plane | `ansible/playbooks/bootstrap-control-plane.yml` | [Production runbook](production-oidc-runbook.md) |
| Upgrade installed OS packages | `ansible/playbooks/os-maintenance.yml` | [OS maintenance](os-maintenance.md) |
| Configure identity | `ansible/playbooks/authentik.yml` | [Identity bootstrap](authentik-bootstrap.md) |
| Configure VPN control plane and DNS | `ansible/playbooks/netbird-control-plane.yml`, `netbird-dns.yml` | [NetBird operations](netbird-operations.md) |
| Export private monitoring metrics | `ansible/playbooks/monitoring.yml` | [Monitoring](environment-monitoring.md) |
| Prepare off-host backups | `ansible/playbooks/backups.yml` | [Backup protocol](hou4-backup-protocol.md) |
| Restore and publish a replacement host | `ansible/playbooks/restore-production-host.yml`, `publish-production-recovery.yml` | [Recovery](production-host-recovery.md) |
| Revoke user access | `scripts/offboard-user.py` | [Offboarding](operator-offboarding.md) |
| Renew controller-managed TLS | `scripts/controller-tls.py` | [Controller TLS](controller-tls.md) |

The [documentation index](README.md) identifies test-only tools and historical
procedures. The legacy direct-issuer NetBird cutover is outside routine provisioning.

## Environment targeting

The isolated HOU1/HOU4 lab uses a privately configured namespace, separate hosts
and a separate NetBird account. See the [recorded deployment](evidence/isolated-lab-2026-11-17.md).
The default `hou1_test_init` and `hou1_test` groups remain empty; select lab hosts
through private inventories and independently verified SSH keys. The former test
deployment is production. Keep production hosts in `prod_env`; rehearsal hosts may use the
existing `isolated_test_vps` group instead of `test_env`.

Managed-host entry points run `tasks/validate-target.yml` before connections or
controller changes, including component-tag runs. It binds inventory membership
to `cms_environment`, NetBird server group, identity profile and connection
address. CMS uses `production`; Authentik and `deploy_environment` use `prod`.
Production Authentik entry points require matching explicit identity inputs.
Both repositories enable SSH host-key checking; verify keys before bootstrap or
replacement, and retain them for public and VPN addresses.

Direct SSH tools use [explicit address and host-key checks](probes/rehearsal-targets.md)
through `scripts/ssh_target.py`. Old fixture domains, containers and paths still
need review before use with a newly provisioned test environment.

## Execution locations

[Controller responsibilities](controller-responsibilities.md) distinguish persistent
operations from the coding agent and record the future separation handoff.

- The controller runs Ansible, decrypts deployment inputs, validates release
  artifacts and manages TLS issuance and renewal. Local tests use disposable fixtures.
- HOU1 runs OS security, the NetBird client, application/Nginx, Authentik/PostgreSQL
  and the NetBird server/dashboard. Host jobs collect metrics and prepare backups.
- HOU4 has its own repository. It runs monitoring, synthetic login checks and
  restricted collection of HOU1's encrypted recovery points.

The [webstack](../ansible/playbooks/roles/webstack/README.md) and
[Authentik](../ansible/playbooks/roles/authentik/README.md) role guides describe
task phases, required inputs and owned resources.
[Compose integration](../ansible/playbooks/roles/app_compose/README.md) owns the
shared override; [shared ingress](../ansible/playbooks/roles/shared_ingress/README.md)
prepares its networks and mounts; [activation](../ansible/playbooks/roles/compose_runtime/README.md)
applies changed service inputs and retains failed attempts for retry.
The [test source owner](../ansible/playbooks/roles/test_application_source/README.md)
refreshes the isolated VM's local Git remote from the selected release bundle.

## Configuration sources and outputs

| Location | Responsibility |
| --- | --- |
| Role `defaults/main.yml` | Component defaults owned by that role, such as image versions, resource limits and backup schedules |
| Inventory and `group_vars` | Host groups, environment settings, shared paths, network topology and identity profiles |
| SOPS inventory and component bundles | Encrypted deployment inputs with environment or job-specific access |
| Private release-input file | Selected image/revision and current deployment overrides, including paths, networking and integrations |
| `app_source_directory` | Verified Git source, separate from the stable `app_directory` runtime root |
| Generated host configuration | Compose, Nginx, service environments and host-job configuration rendered from inputs |

Treat generated `.env` files as outputs. Change their declared inputs and render
them through the owning role rather than editing or synchronizing runtime copies.
Inventory overrides role defaults; private `-e @file` inputs override inventory.
Keep shared paths and topology in inventory because recovery and standalone
playbooks consume them without running the application roles.
The [SOPS/age guide](sops-age-secrets.md) documents keys, bundles and recovery access.

## Dependency maintenance and vulnerability reports

Python pins remain in `requirements-dev.txt`/`requirements-tooling.txt`, collections
in `ansible/requirements.yml`, and component images in role defaults/shared
inventory. `.github/ci-dependencies.json` owns CI image/browser pins and downloaded
tool version/checksum pairs. Update age/SOPS versions and verified SHA256s
together; Renovate discovers them but leaves these checksum-paired updates manual.
Recovery helpers and historical fixtures retain their own compatibility contract.

GitHub release-version inputs (including Trivy) remain release tags, because
installer inputs cannot consume commit SHA pins. Digest pinning stays enabled for
GitHub Actions references and container images. CI tests native version replacement
and the pinning scope.

`renovate.json` configures the hosted Renovate GitHub App: weekly routine PRs
on Monday before 06:00 America/Chicago, at most three open routine PRs and two new per
hour, no automerge, and digest pinning. Supported vulnerability-alert PRs can
bypass the routine schedule and limits. Python minor/patch updates are grouped;
identity, VPN and PostgreSQL updates remain separate compatibility changes. Existing guards still
apply; a bot PR does not establish compatibility or authorize deployment. Enable
the [Renovate app](https://github.com/apps/renovate) for this repository after the
configuration reaches the default branch. CI validates configuration and performs
local extraction; it does not run the update bot or hold deployment credentials.

Python requirements use strict release filtering against the minimum controller
interpreter, Python 3.12. PyPI releases requiring a newer Python are excluded;
missing Python metadata still requires CI validation. Change this baseline with
the controller/CI support policy. CI interpreter updates are also limited to
`3.12.x`; moving to a newer Python minor requires changing the interpreter rule,
PyPI constraint and workflows together after checking controller compatibility.
The workflow's `3.12` selector already receives Python 3.12 patch releases.
CI tests native package filtering, interpreter extraction and version filtering,
and checks workflow alignment. Action-reference updates remain independent.

`.github/workflows/dependencies.yml` validates with Renovate 45.4.0 on its own
Node toolchain and checks native extraction against the declared Python,
collection, image and CI tool versions/digests. `scripts/check_renovate_extraction.py`
rejects missing versions or lost image digests. To reproduce using that toolchain:

```sh
renovate-config-validator --strict --no-global renovate.json
RENOVATE_PACKAGE_DIR=/path/to/node_modules/renovate node --test tests/renovate-python.test.mjs
LOG_LEVEL=debug LOG_FORMAT=json renovate --platform=local --dry-run=extract > /tmp/renovate-extraction.jsonl
.venv/bin/python scripts/check_renovate_extraction.py /tmp/renovate-extraction.jsonl
```

The same workflow runs Trivy on PRs, main pushes, dispatch and daily at 10:23 UTC.
`trivy.yaml` keeps all vulnerability severities, unfixed findings and development
dependencies visible without making findings a release gate. Scanner/vulnerability-database
errors and missing manifest coverage fail the job. Reports and a summary are
retained as CI artifacts for 30 days; extraction logs for 14 days.

After setup and installing Trivy 0.76.2, run:

```sh
make dependency-images
make security-scan REPORT_DIR=/tmp/new-dependency-scan
```

`TRIVY_BIN` selects the scanner; `TRIVY_CACHE_DIR` selects its database/analysis
cache. Image exports need temporary disk space; set `TMPDIR` to a filesystem
large enough for the uncompressed image when local `/tmp` is small. Use a new/empty output directory for each attempt. `security_scan.py` owns
its JSON reports, `scan-index.json` and `summary.md`; failed attempts are retained.
The scanner stages only declared requirements, without private inventories,
secrets, database files or Ansible evaluation. The image list is generated from
public defaults by `dependency_inventory.py`; scalar substitutions are supported,
unresolved expressions fail, and no hosts are contacted.

This covers repository-default images and Python packages, including optional
components. It is not a deployed inventory or service acceptance: private image
overrides, host OS packages, Galaxy collections and separately downloaded tools
need their own operational/advisory coverage. The application repository scans its
exact built image and supports a separately selected deployed digest. Keep actual
deployment selections in private inputs; do not infer them from main or tags.

## Reproducibility work

The [intervention audit](deployment-interventions.md) assigns the lab's manual
steps to code, private inputs or external prerequisites. The
[deployment workflow](deployment-workflow.md) describes the supported automation.
The [fresh-host result](evidence/lab-bootstrap-2026-11-19.md) records bootstrap
and repeat checks. [Capture coordination](evidence/capture-coordination-2026-11-19.md)
records the subsequent deployment/backup exclusion and controller-loss checks.
The [clean recovery replay](evidence/uninterrupted-replay-2026-11-20.md) records
uninterrupted restore, publication, backup finalization, unchanged repeat and reboot.
The [unattended follow-up](evidence/unattended-lab-2026-11-20.md) records scoped
renewal scheduling, coordinated delivery, source metrics and periodic reader checks.
The [identity follow-up](evidence/identity-failure-matrix-2026-11-23.md) records
human access acceptance and the updated failure matrix. Declared base-user
permissions belong to encrypted inputs consumed by `identity_admission`; its
controller timer reconciles external users after first login.
Keep reusable logic in Git and private values outside it.
`scripts/lab_finalize.py` orders restore finalization through component playbooks;
`lab_backup_client.py` shares pinned backup transport and offline verification
with the failure matrix. Source configuration stays under admission; writer
recovery and capture start after release. Scheduling activates after verification.
The [ingress migration sequence](ingress-separation.md) records the routing,
TLS/monitoring and recovery dependencies. Independent ingress is opt-in through
`shared_ingress_independent`; the combined project remains the default.
The [application lifecycle plan](application-lifecycle-plan.md) defines portable
health, storage-recovery and shutdown behavior before further orchestration work.
