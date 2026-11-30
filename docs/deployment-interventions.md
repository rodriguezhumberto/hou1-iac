# Deployment ownership and prerequisites

Existing playbooks own resources and generated files; controller workflows
coordinate those owners. Private inputs declare environment-specific values.
Use the [managed workflow](deployment-workflow.md) for existing hosts and the
[bootstrap procedure](probes/lab-bootstrap.md) for a fresh isolated installation.
Recorded outcomes belong in the [evidence index](evidence/README.md).

| Responsibility | Owner and required boundary |
| --- | --- |
| VM disks, addresses, autostart and provider firewall | Provisioning project; bind the replacement to its verified address/MAC and applied-policy digest. Keep independent console access and only one active control-plane identity. |
| Inter-host transport | Provisioning and VPN policy; declare HOU4 → HOU1 TCP 443 and bidirectional UDP 3478/51820/51821. HTTPS alone does not establish UDP connectivity or enrollment. |
| Bootstrap and container DNS | Opt-in lab DNS roles, Docker configuration and `lab_dns_containers`; prepare resolution before package/container startup, preserve provider settings and derive narrow allowances from declared networks. |
| Controller command transport | `scripts/lab-network.py`; private network/resolver views and explicit pinned SSH. Peer creation/enrollment remains a separate private prerequisite. |
| Inventories and access handoff | `scripts/prepare-lab.py`; reference repository defaults, retain reviewed private overrides and prove fresh VPN-only SSH before selecting managed profiles. |
| Secrets and capabilities | Scoped encrypted inputs and their preparation owners; preserve identities on retry, validate recipients and provider/registry authorization, and keep decryption rights separate by consumer. |
| Release selection and source mirror | [Input contracts](lab-inputs.md) bind the CI receipt, source bundle, role groups and capability fingerprints. `test_application_source` imports the selected bundle for bootstrap and updates. |
| Identity and synthetic passwords | Existing identity/VPN roles own users and grants. Explicit `rehearsal-identities.yml` seeds only declared test passwords; private policy inputs must declare any required sentinel groups. |
| TLS and ingress startup | Webstack and controller TLS own challenge paths, bootstrap import, strict rotation and receiver validation. Named executor profiles keep renewal configuration and sudoers separate. |
| Activation and reboot | Compose activation repairs selected consumers; boot units wait for required VPN addresses without making ingress depend on VPN readiness. |
| Deployment and backup ordering | Managed workflow, failure matrix, identity admission and TLS gateway share capture admission. Direct Ansible/reboot paths remain outside it; preserve writer recovery. |
| Capture, collection and restore | Source and receiver roles own encrypted points and transfer receipts; controller-only offline verification and live service restore establish different claims. |
| Acceptance observations | Workflow owns runtime/source/TLS/HTTPS checks. Private login/reboot observers need explicit targets, immutable inputs and separate failure records. |

## Operating constraints

- Validate target identity and frozen inputs before host changes. Managed host
  selection requires explicit extra-vars; an unmatched pattern is an error.
- Keep controller-local peer installation outside wrappers setting
  `NoNewPrivileges`. Bind private API/container address pins to the reviewed
  endpoint while retaining normal TLS verification.
- Verify fresh SSH during cutover; an earlier deployment checkpoint does not
  establish that access still works. Ingress-stop drills require independent
  recovery and a VM-local restart timer because ingress carries VPN management.
- Run destructive drills separately from routine reconciliation. Retain the
  failure and cleanup result even when a later attempt succeeds.
- Controller reconstruction and production replacement have separate acceptance
  procedures; existing-host reconciliation does not prove either one.
