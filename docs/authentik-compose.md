# Authentik Compose deployment

Select a private inventory through [inventory setup](../README.md#before-running-ansible).
Run the [capacity and firewall gate](authentik-host-policy.md) before deploying.

```bash
cd ansible
ansible-playbook -i /private/test/inventory.yml playbooks/authentik.yml \
  -e target_hosts=hou1_test -e deploy_environment=test
ansible-playbook -i /private/production/inventory.yml playbooks/authentik.yml \
  -e target_hosts=hou1_prod -e deploy_environment=prod
```

Select the matching secret bundle and scoped keys. For ingress, select the
environment network and install the certificate first in controller-managed mode.
See [SOPS/age](sops-age-secrets.md) and [ingress](authentik-ingress.md).

## Identity and database upgrades

Use the [isolated migration procedure](authentik-upgrade.md) for Authentik
series or PostgreSQL major changes. Keep the existing host PGDATA and media
mounts when upgrading. Signed media URLs protect stored files, and the trusted
branded login template loads CSS and JavaScript directly so it can display
without an unsigned file route.

If activation fails, consult [Authentik recovery](authentik-backup-restore.md).
Recover Authentik data from a verified compatible archive.
