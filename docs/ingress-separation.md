# Independent ingress migration

Separate Nginx from application lifecycle so replacing the application backend
keeps the VPN control-plane proxy running. Use an application release with
dynamic Docker DNS discovery and independent readiness.

Set `shared_ingress_independent: true` in reviewed private inputs to activate
the split. For explicit TLS, identity, VPN and monitoring consumers, select
`shared_ingress_compose_directory`, `shared_ingress_compose_project` and
`shared_ingress_compose_file`. Confirm the applicable defaults in the
[role inputs](../ansible/playbooks/roles/shared_ingress/defaults/main.yml).

## Acceptance and rollback

1. Freeze the application image and source, infrastructure revisions and private
   inputs. Verify a current encrypted recovery point.
2. Validate both Compose projects and the split recovery manifest offline.
   Record the old selectors and arm VM-local rollback. Keep console access
   available and run the listener transfer on the host so controller SSH loss
   cannot interrupt it.
3. Verify VPN SSH, TLS renewal, identity and VPN endpoints, application routing
   and monitoring before disarming rollback.
4. Repeat with unchanged inputs. Stop and replace the application backend at a
   different address. Verify ingress stays available and resumes routing.
5. Rehearse rollback and recover from an encrypted point on an empty test host.
   Record existing-host adoption and fresh-host results separately.

Ingress-stop drills interrupt the VPN control-plane endpoint and need their own
local recovery timer. [Application lifecycle evidence](evidence/application-lifecycle-2026-11-17.md)
records the application-side readiness and shutdown work.
