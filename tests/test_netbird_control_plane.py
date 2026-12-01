"""Render colocated infrastructure and validate it with Compose and Nginx parsers."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

from helpers import ROOT, ROLES, guard_play, netbird_vars, run_play, run_plays
from compose_fixtures import local_tasks


class ControlPlaneTest(unittest.TestCase):
    def variables(self, directory):
        return {
            'netbird_domain': 'netbird.example.org',
            'netbird_management_url': 'https://netbird.example.org',
            'primary_domain': 'example.org', 'new_user': 'test-user', 'secondary_domain': 'example.net',
            'app_directory': directory + '/app',
            'netbird_control_plane_directory': directory + '/server',
            'netbird_backup_directory': directory + '/backups',
            'netbird_control_plane_secrets': {name: base64.b64encode(bytes([i]) * 32).decode()
                for i, name in enumerate(['relay_auth_secret', 'store_encryption_key',
                                          'cookie_encryption_key'])},
        }

    def test_colocation_guards(self):
        tasks = [{'ansible.builtin.import_tasks': str(ROLES / 'netbird_control_plane/tasks/validate.yml')}]
        plays = []
        for overrides, valid in [({}, True),
                ({'netbird_domain': 'example.org'}, False),
                ({'netbird_ingress_proxy_ip': '192.168.99.2'}, False),
                ({'netbird_ingress_dynamic_range': '172.30.80.0/29'}, False),
                ({'netbird_ingress_dynamic_range': '172.30.81.0/30'}, False),
                ({'netbird_groups': ['test-servers', 'test-servers']}, False),
                ({'netbird_groups': ['All']}, False),
                ({'netbird_server_image': 'netbirdio/netbird-server:latest'}, False),
                ({'netbird_dashboard_image': 'netbirdio/dashboard:v2.100.0'}, True),
                ({'netbird_dashboard_image': 'netbirdio/dashboard:latest'}, False),
                ({'netbird_dashboard_image': 'netbirdio/dashboard:v2.100.0@sha256:bad'}, False)]:
            plays.append(guard_play({**self.variables('/tmp/hou1-test'), **overrides},
                                    tasks, None if valid else 'Validate colocated control-plane settings'))
        result = run_plays(plays)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_management_guard_cannot_be_bypassed_by_deploy_tag(self):
        variables = {**self.variables('/tmp/hou1-test'), **netbird_vars(),
                     'ansible_host': '203.0.113.10'}
        result = run_play(variables, [
            {'ansible.builtin.import_role': {'name': 'netbird_common'}, 'tags': ['always']}],
            extra_args=['--tags', 'deploy'])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('subsequent runs must use the declared NetBird address', result.stdout)

    def test_shared_inventory_and_production_only_target(self):
        inventory = yaml.safe_load((ROOT / 'ansible/inventory/inventory.yml').read_text())
        # Copy the real group variable files without loading encrypted secrets.
        children = inventory['all']['children']
        for group in ['test_env', 'prod_env']:
            children[group]['vars'] = yaml.safe_load(
                (ROOT / ('ansible/inventory/group_vars/' + group + '.yml')).read_text())
        # The production identity is reused, not duplicated under a new alias.
        self.assertEqual(list(children['netbird_control_plane']['hosts']), ['prod_hou1'])
        self.assertIn('prod_hou1', children['prod_env']['children']['hou1_prod']['hosts'])
        tasks = [
            {'ansible.builtin.assert': {'that': [
                "netbird_domain == 'netbird.example.org'",
                "netbird_management_url == 'https://netbird.example.org'",
                "netbird_server_image == 'netbirdio/netbird-server:' ~ netbird_version",
                "(inventory_hostname == 'prod_hou1') == ('netbird_control_plane' in group_names)",
            ]}},
        ]
        result = run_play({'primary_domain': 'example.org', 'new_user': 'test-user',
            'test_netbird_ip': '100.90.0.10', 'prod_netbird_ip': '100.90.0.1'},
            tasks, inventory_source=inventory, hosts='hou1_prod:hou1_test')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        target_tasks = [{'ansible.builtin.import_tasks': str(ROLES / 'netbird_control_plane/tasks/target.yml')}]
        guard = 'Restrict the control plane to the existing production host'
        plays = []
        for hosts, overrides, valid in [
                ('netbird_control_plane', {}, True), ('hou1_test', {}, False),
                ('netbird_control_plane', {'target_hosts': 'hou1_test'}, False)]:
            plays.append(dict(guard_play(overrides, target_tasks, None if valid else guard),
                              hosts=hosts))
        result = run_plays(plays, inventory_source=inventory)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_application_runs_do_not_deploy_control_plane(self):
        app_play = yaml.safe_load((ROOT / 'ansible/playbooks/hou1.yml').read_text())[0]
        self.assertNotIn('netbird_control_plane', [item['role'] for item in app_play['roles']])
        control_play = yaml.safe_load(
            (ROOT / 'ansible/playbooks/netbird-control-plane.yml').read_text())[0]
        self.assertEqual(control_play['hosts'], 'netbird_control_plane')
        self.assertNotIn('vars', control_play)
        # Real Ansible task expansion catches role/include changes as well.
        result = run_play({'primary_domain': 'example.org'}, [
            {'ansible.builtin.import_role': {'name': 'webstack'}},
        ], extra_args=['--list-tasks'])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('netbird_control_plane', result.stdout)
        self.assertNotIn('STUN', result.stdout)
        self.assertNotIn('combined server', result.stdout)

    def test_secret_generation_is_persistent_and_private(self):
        generator = ROLES / 'netbird_control_plane/files/create-secrets.py'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'secrets.json'
            result = subprocess.run([sys.executable, str(generator), str(path)], capture_output=True)
            self.assertEqual(result.returncode, 0)
            original = path.read_bytes()
            values = json.loads(original)
            self.assertEqual(len(set(values.values())), 3)
            self.assertTrue(all(len(base64.b64decode(v)) == 32 for v in values.values()))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            result = subprocess.run([sys.executable, str(generator), str(path)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_bytes(), original)

    def initialization_tasks(self):
        tasks = yaml.safe_load((ROLES / 'netbird_control_plane/tasks/main.yml').read_text())
        first = next(i for i, task in enumerate(tasks)
                     if task.get('register') == 'netbird_secrets_stat')
        last = next(i for i, task in enumerate(tasks)
                    if task.get('name') == 'Never regenerate encryption keys for existing server data')
        generate = next(task for task in tasks
                        if task.get('name') == 'Generate persistent random encryption secrets only once')
        generate['ansible.builtin.command']['argv'][1] = str(
            ROLES / 'netbird_control_plane/files/create-secrets.py')
        return tasks[first:last + 1] + [generate]

    def test_cache_only_data_allows_initial_secret_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            plays, roots = [], []
            for label, caches, existing in [
                    ('empty', [], False),
                    ('cache-only', ['GeoLite2-City_20261013.mmdb', 'geonames_20261013.db'], False),
                    ('multiple-dates', ['geonames_20261013.db', 'geonames_20261101.db'], False),
                    ('existing', ['GeoLite2-City_20261013.mmdb', 'geonames_20261013.db'], True)]:
                root = Path(directory) / label
                (root / 'data').mkdir(parents=True)
                for name in caches:
                    (root / 'data' / name).write_bytes(b'fixture-cache')
                if existing:
                    (root / 'secrets.json').write_bytes(b'existing-secret-material')
                    (root / 'data' / 'store.db').write_bytes(b'existing-account-data')
                roots.append((root, caches, existing))
                # Repeating the real guard and generator proves existing keys
                # survive both a cache-only bootstrap and an established store.
                plays.append(dict(variables={'netbird_control_plane_directory': str(root)},
                                  tasks=self.initialization_tasks() * 2))
            result = run_plays(plays)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for root, caches, existing in roots:
                secret = root / 'secrets.json'
                if existing:
                    self.assertEqual(secret.read_bytes(), b'existing-secret-material')
                    self.assertEqual((root / 'data/store.db').read_bytes(), b'existing-account-data')
                else:
                    self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
                    self.assertTrue(all(len(base64.b64decode(value)) == 32
                                        for value in json.loads(secret.read_bytes()).values()))
                for name in caches:
                    self.assertEqual((root / 'data' / name).read_bytes(), b'fixture-cache')

    def test_account_data_without_secrets_is_not_reinitialized(self):
        with tempfile.TemporaryDirectory() as directory:
            plays, roots = [], []
            for label, name, kind in [
                    ('database', 'store.db', 'file'),
                    ('json', 'store.json', 'file'),
                    ('hidden', '.state', 'file'),
                    ('directory', 'store', 'directory'),
                    ('cache-directory', 'geonames_20261013.db', 'directory'),
                    ('cache-link', 'GeoLite2-City_20261013.mmdb', 'link'),
                    ('unknown-cache-name', 'geonames_archive.db', 'file'),
                    ('city-wal', 'GeoLite2-City_20261013.mmdb-wal', 'file'),
                    ('geonames-wal', 'geonames_20261013.db-wal', 'file')]:
                root = Path(directory) / label
                data = root / 'data'
                data.mkdir(parents=True)
                (data / 'GeoLite2-City_20261101.mmdb').write_bytes(b'fixture-cache')
                (data / 'geonames_20261101.db').write_bytes(b'fixture-cache')
                entry = data / name
                if kind == 'directory':
                    entry.mkdir()
                    (entry / 'state.db').write_bytes(b'account-state')
                elif kind == 'link':
                    entry.symlink_to(data / 'GeoLite2-City_20261101.mmdb')
                else:
                    entry.write_bytes(b'account-state')
                roots.append(root)
                plays.append(guard_play(
                    {'netbird_control_plane_directory': str(root)}, self.initialization_tasks(),
                    'Never regenerate encryption keys for existing server data'))
            result = run_plays(plays)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(all(not (root / 'secrets.json').exists() for root in roots))

    def test_rendered_stack_and_ingress(self):
        nginx = os.environ.get('NGINX_BIN') or shutil.which('nginx')
        compose = ([os.environ['COMPOSE_BIN']] if os.environ.get('COMPOSE_BIN') else
                   ['docker', 'compose'] if shutil.which('docker') else
                   [shutil.which('docker-compose')] if shutil.which('docker-compose') else None)
        self.assertTrue(nginx and compose, 'Install Nginx and Docker Compose (or set NGINX_BIN/COMPOSE_BIN).')
        with tempfile.TemporaryDirectory() as directory:
            paths = Path(directory)
            app = paths / 'app'
            app.mkdir()
            subprocess.run(['git', 'init', str(app)], check=True, capture_output=True)
            server = paths / 'server'
            server.mkdir()
            (server / 'data').mkdir()
            templates = ['compose.yaml', 'config.yaml', 'dashboard.env',
                         'nginx.conf', 'backup.sh']
            tasks = [{'ansible.builtin.copy': {
                'dest': str(paths / name),
                'content': "{{ lookup('template', '" + str(ROLES / 'netbird_control_plane/templates' / (name + '.j2')) + "') }}",
            }} for name in templates]
            result = run_play(self.variables(directory), tasks)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            config = yaml.safe_load((paths / 'config.yaml').read_text())['server']
            self.assertEqual(config['store']['engine'], 'sqlite')
            self.assertEqual(config['auth']['issuer'], 'https://netbird.example.org/oauth2')
            self.assertEqual(config['reverseProxy']['trustedPeers'], ['172.30.80.2/32'])
            self.assertEqual(len(base64.b64decode(config['store']['encryptionKey'])), 32)
            (paths / 'dashboard.env').replace(server / 'dashboard.env')
            (paths / 'compose.yaml').replace(server / 'compose.yaml')
            cp = subprocess.run(compose + ['-f', str(server / 'compose.yaml'), 'config', '--format', 'json'],
                                text=True, capture_output=True)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            stack = json.loads(cp.stdout)
            self.assertEqual(set(stack['services']), {'netbird-server', 'dashboard'})
            self.assertEqual(stack['services']['netbird-server']['ports'][0]['protocol'], 'udp')
            self.assertEqual(stack['services']['netbird-server']['ports'][0]['published'], '3478')
            self.assertNotIn('ports', stack['services']['dashboard'])
            self.assertNotIn('privileged', stack['services']['netbird-server'])
            self.assertEqual(stack['services']['netbird-server']['environment']['NB_SETUP_PAT_ENABLED'], 'true')
            # Compose must correctly merge a list-style app network with the
            # mapping-style override and retain all original ingress settings.
            base = {'services': {'astro-app': {'image': 'node:24'},
                'nginx': {'image': 'nginx:alpine',
                'ports': ['80:80', '443:443'], 'volumes': ['./original.conf:/etc/nginx/templates/default.conf.template:ro'],
                'networks': ['app-network']}}, 'networks': {'app-network': {}}}
            (app / 'docker-compose.yml').write_text(yaml.safe_dump(base))
            integration = local_tasks('app_compose')
            result = run_play(self.variables(directory), integration)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            merged = subprocess.run(compose + ['--project-directory', str(app), 'config', '--format', 'json'],
                text=True, capture_output=True)
            self.assertEqual(merged.returncode, 0, merged.stderr)
            service = json.loads(merged.stdout)['services']['nginx']
            self.assertEqual(set(service['networks']), {'app-network', 'netbird-ingress'})
            self.assertEqual(service['networks']['netbird-ingress']['ipv4_address'], '172.30.80.2')
            self.assertEqual(len(service['volumes']), 3)
            self.assertEqual(len(service['ports']), 2)
            # An Authentik attachment belongs on the service as an empty/null
            # map; only the top-level declaration accepts external and name.
            # Include the former broken map to verify reruns repair it too.
            for previous in [{}, {'services': {'nginx': {'networks': {
                    'authentik-ingress': {'external': True, 'name': 'hou1-authentik-test'}}}}}]:
                (app / 'docker-compose.override.yml').write_text(
                    '# Managed by hou1-iac.\n' + yaml.safe_dump(previous))
                result = run_play({**self.variables(directory),
                    'authentik_enable_ingress_network': True,
                    'authentik_active_network': 'hou1-authentik-test'}, integration)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                merged = subprocess.run(compose + ['--project-directory', str(app), 'config', '--format', 'json'],
                    text=True, capture_output=True)
                self.assertEqual(merged.returncode, 0, merged.stderr)
                model = json.loads(merged.stdout)
                self.assertIn('authentik-ingress', model['services']['nginx']['networks'])
                self.assertEqual(model['networks']['authentik-ingress']['name'], 'hou1-authentik-test')
                self.assertTrue(model['networks']['authentik-ingress']['external'])
            subprocess.run(['bash', '-n', str(paths / 'backup.sh')], check=True)
            # Use a throwaway certificate and local temp paths for syntax-only
            # validation. No Nginx server, DNS lookup, or VPN is started.
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                '-keyout', str(paths / 'key.pem'), '-out', str(paths / 'cert.pem'),
                '-days', '1', '-subj', '/CN=netbird.example.org'],
                check=True, capture_output=True)
            ingress = (paths / 'nginx.conf').read_text()
            self.assertRegex(ingress, r'location = /api/setup \{\s*return 403;\s*\}')
            self.assertIn('grpc_pass grpc://$netbird_server;', ingress)
            self.assertIn('proxy_set_header Upgrade $http_upgrade;', ingress)
            self.assertIn('location ^~ /api/setup/', ingress)
            ingress = ingress.replace('listen 80;', 'listen 18080;').replace('listen 443 ssl;', 'listen 18443 ssl;')
            ingress = ingress.replace('/etc/letsencrypt/live/netbird.example.org/fullchain.pem', str(paths / 'cert.pem'))
            ingress = ingress.replace('/etc/letsencrypt/live/netbird.example.org/privkey.pem', str(paths / 'key.pem'))
            (paths / 'main.conf').write_text('pid ' + str(paths / 'nginx.pid') + ';\n'
                'error_log stderr;\nevents {}\nhttp {\naccess_log off;\n'
                'client_body_temp_path ' + str(paths / 'body') + ';\n'
                'proxy_temp_path ' + str(paths / 'proxy') + ';\n'
                'fastcgi_temp_path ' + str(paths / 'fastcgi') + ';\n'
                'uwsgi_temp_path ' + str(paths / 'uwsgi') + ';\n'
                'scgi_temp_path ' + str(paths / 'scgi') + ';\n' + ingress + '\n}\n')
            check = subprocess.run([nginx, '-t', '-p', directory, '-c', str(paths / 'main.conf')],
                                   text=True, capture_output=True)
            self.assertEqual(check.returncode, 0, check.stderr)


if __name__ == '__main__':
    unittest.main()
