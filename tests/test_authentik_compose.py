from pathlib import Path
import unittest
import yaml

from helpers import read_task_phases

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / 'ansible/playbooks/roles/authentik/templates/compose.yaml.j2'


class AuthentikComposeTest(unittest.TestCase):
    def test_compose_has_pinned_images_health_gate_limits_and_private_database(self):
        compose = TEMPLATE.read_text()
        for required in [
                'image: {{ authentik_image }}',
                'image: {{ authentik_postgres_image }}',
                'condition: service_healthy', 'healthcheck:', 'mem_limit:', 'cpus:',
                'pids_limit:', 'restart: unless-stopped', 'max-size: "20m"',
                'internal: true', 'expose: [\'9000\']']:
            self.assertIn(required, compose)
        self.assertNotIn('5432:', compose)
        self.assertNotIn('ports:', compose)
        self.assertIn('PGDATA: /var/lib/postgresql/data', compose)
        self.assertIn('{{ authentik_data_root }}/postgres:/var/lib/postgresql/data', compose)
        self.assertEqual(compose.count('{{ authentik_data_root }}/media:/data/media'), 2)
        self.assertNotIn(':/media\n', compose)

    def test_ingress_forwards_oidc_and_restricts_admin_paths(self):
        ingress = (ROOT / 'ansible/playbooks/roles/authentik/templates/nginx.conf.j2').read_text()
        for required in ['/.well-known', 'JWKS', 'proxy_set_header X-Forwarded-Proto https', 'proxy_set_header Upgrade', '/if/admin/', '/api/v3/', 'allow {{ netbird_subnet }}', 'deny all']:
            self.assertIn(required, ingress)

    def test_test_and_prod_state_are_variable_separated(self):
        tasks = yaml.safe_dump(read_task_phases('authentik'))
        self.assertIn('authentik_environment in [\'test\', \'prod\']', tasks)
        self.assertIn('/var/lib/hou1-authentik/(test|prod)', tasks)

    def test_environment_restricts_forwarded_headers_without_unsigned_file_bypass(self):
        ingress = (ROOT / 'ansible/playbooks/roles/authentik/templates/nginx.conf.j2').read_text()
        self.assertNotIn('location ^~ /media/', ingress)
        env = (ROOT / 'ansible/playbooks/roles/authentik/templates/authentik.env.j2').read_text()
        self.assertIn('AUTHENTIK_LISTEN__TRUSTED_PROXY_CIDRS=', env)
        self.assertIn('authentik_proxy_network_cidrs', env)
        self.assertNotIn('0.0.0.0/0', env)
        self.assertIn('AUTHENTIK_LISTEN__HTTP=0.0.0.0:9000', env)
