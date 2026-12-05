# Lab deployment intervention record

The [initial lab run](evidence/isolated-lab-2026-11-17.md) needed manual network,
input and access corrections. The [2026-11-24 status](cleanup-plan.md) links later
acceptance and identifies unresolved gates.

- The provisioning project owns hypervisor firewall policy. Verify HOU4 to HOU1
  TCP 443 and bidirectional UDP 3478, 51820 and 51821. HTTPS alone does not prove
  relay traffic or peer enrollment.
- Rehearse ingress interruption with console access and a VM-local restart timer.
  An early Nginx-stop drill interrupted VPN administration.
- Keep decryption access scoped by consumer. Verify provider, registry and owner
  recovery access separately from local input validation.
- Record controller handoff separately from host replacement. The accepted
  host rebuild does not prove independent controller recovery.
