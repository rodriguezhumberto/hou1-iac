# Isolated lab acceptance — 2026-11-17

This records distinct deployment, repair and adoption runs on isolated HOU1/HOU4
hosts. Private inputs, snapshots and receipts remain under the controller's
`/home/dev/.ssh/hou-lab/` state. Actual endpoints are private inputs.
Initial infrastructure: HOU1 `35b6cad` (TLS repair), `f553c61` (boot retry),
HOU4 `a985105`. Application: `9facf295fb28987a4f1b2cc6b20a02eb031fe4af`, image
`sha256:4037850b0170bbcb23eb693c5d13b8dc024569b4f29beb24dd1087b15c4a53a4`.

## Initial deployment and recovery

Bootstrap, monitoring, three HTTPS probes, pinned VPN-only SSH/sudo and internal
reader login/write-denial/logout passed. Unchanged reconciliation preserved eight
HOU1 and four HOU4 container IDs; Nginx label and Prometheus retention changes
recreated only their consumers. Reconciliation repaired stopped application and
exporter services. Component backup checks passed; unified off-host recovery was
not tested.

An ingress-stop drill lacked a local restart timer and required console recovery.
HOU1 boot then left Uptime Kuma stopped because its VPN address was absent;
tagged reconciliation repaired it without changing IDs. This was manual repair,
not autonomous recovery. After `f553c61`, a separate controlled HOU1 reboot passed:
private SSH returned in 46.1 seconds and eight ready containers in 62.8 seconds,
with IDs preserved. HOU4 reboot passed in 57.1/57.5 seconds for SSH/readiness;
its shutdown `down` operation changed IDs across reboot. IDs stayed stable
between unchanged reconciliations, not across that HOU4 reboot.

## Managed workflow acceptance

HOU1 `f6d349a`/HOU4 `782771f` passed ordered reconciliation; HOU1 `d57c00a`
passed standalone verification. Both used frozen private inputs and maintained
transport, preserving container IDs, image/source/TLS and three HTTPS checks.
Namespaces, dropped capabilities and global resolver/routes were checked.
The first attempt failed before host changes because global SSH overrides
reached delegated controller tasks. Host-scoped transport corrected the retry;
failed and successful receipts remain separate under `workflow-runs/`.

## Maintained DNS adoption and repeat

Adoption used HOU1 `d614ff5`/HOU4 `033864c`; repeat/verification used HOU1
`b208b63` with the same HOU4 ref. Provider resolver drop-ins and symlinks were
preserved; legacy lab overrides were removed. Identical Docker DNS was adopted
without restarting Docker. Narrow network-derived UFW rules replaced old rules.
All twelve container records and HTTPS/image/source/TLS checks stayed stable.
DNS files, networks and firewall rules matched across repeat with no DNS restart.
The wrapper's private hosts view replaced its dependency on old global hostname
pins, preserving global hosts/resolver/routes and verifying all four names.
This proved adoption on existing hosts, not fresh-host bootstrap.

## Controller input contracts

HOU1 `5a05479`/HOU4 `77e56ec` passed version 2 read-only checks: CI receipt/source
bundle, role/client names, capabilities and the legacy backup key/recipient pair.
Twelve referenced inputs matched pre-check hashes; all twelve containers and
HTTPS/image/source/TLS checks stayed stable. No deployment, identity mutation or
backup operation ran. Inventory generation and clean-host cutover were outside
this check.

## Generated inventory adoption

HOU1 `8a30b03`/HOU4 `77e56ec` matched 105 HOU1 and 58 HOU4 evaluated variables
and test membership. Fresh pinned, key-only VPN SSH/sudo passed with no socket or
fallback timer. Only the controller selection changed; ordered reconciliation
preserved container IDs and runtime checks. Ciphertext references stayed at the
SOPS plugin's sibling filename. This was existing-host adoption, not bootstrap.

## Ingress prerequisite validation

HOU1 `4aa7a49` passed 59 affected tests, syntax and lint for explicit Compose
selectors while retaining old receiver/recovery compatibility. Application source
`2089f6a` passed disposable Nginx fixtures for absent, late and replaced backends
without ingress restart/reload. This was local prerequisite validation, not a new
CI-backed release or a live ingress migration. See [migration acceptance](../ingress-separation.md).

## Limits

These runs did not establish human Google login, fresh-host restore, unified
backup service restore or independent controller reconstruction. Later results
have their own [dated records](README.md). Current resource responsibilities are
in [deployment ownership](../deployment-interventions.md); ingress-stop drills
require independent recovery and a VM-local restart timer.
