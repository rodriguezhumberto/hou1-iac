"""Check maintained commands/config against native images without a network grant."""
import base64
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

from jinja2 import Environment, StrictUndefined
import yaml

from helpers import DEFAULTS, ROLES, netbird_vars, run_plays


@unittest.skipUnless(shutil.which('docker'), 'Docker is required for native NetBird checks')
class NetBirdImagesTest(unittest.TestCase):
    def setUp(self):
        if subprocess.run(['docker', 'info'], capture_output=True, timeout=15).returncode:
            self.skipTest('Docker daemon unavailable')

    def test_native_client_accepts_rendered_enrollment_and_status_flags(self):
        tasks = yaml.safe_load((ROLES / 'netbird_client/tasks/connect.yml').read_text())
        command = next(task['ansible.builtin.command']['argv'] for task in tasks[0]['block']
                       if task['name'] == 'Connect to the self-hosted management server')
        image = 'netbirdio/netbird:' + DEFAULTS['netbird_version']
        with tempfile.TemporaryDirectory() as directory:
            renders, commands = [], []
            for enrollment in (False, True):
                path = Path(directory) / str(enrollment)
                renders.append(dict(variables={**netbird_vars(), 'netbird_needs_enrollment': enrollment,
                                   'netbird_key_file': {'path': '/tmp/fixture-key'}}, tasks=[
                    {'ansible.builtin.copy': {'dest': str(path),
                        'content': '{{ (' + command.strip()[2:-2] + ') | to_json }}'}},
                ]))
            result = run_plays(renders)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for enrollment in (False, True):
                argv = json.loads((Path(directory) / str(enrollment)).read_text())
                self.assertEqual(argv[:4], ['timeout', '90', 'netbird', 'up'])
                commands.append(argv[3:] + ['--help'])
            commands.append(['status', '--json', '--help'])
            for argv in commands:
                with self.subTest(argv=argv):
                    result = subprocess.run(['docker', 'run', '--rm', '--network', 'none',
                        '--entrypoint', '/usr/local/bin/netbird', image, *argv],
                        capture_output=True, text=True, timeout=180)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertNotIn('unknown flag', result.stdout + result.stderr)

    def test_combined_server_reopens_previous_database_and_embedded_issuer(self):
        engine = Environment(undefined=StrictUndefined)
        engine.filters['to_json'] = json.dumps
        engine.filters['bool'] = bool
        template = engine.from_string((ROLES / 'netbird_control_plane/templates/config.yaml.j2').read_text())
        secrets = {key: base64.b64encode(bytes([index]) * 32).decode() for index, key in enumerate(
            ['relay_auth_secret', 'store_encryption_key', 'cookie_encryption_key'], start=1)}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            (root / 'config.yaml').write_text(template.render(
                cms_environment='test', rehearsal_controller_managed_tls=True,
                netbird_domain='vpn.example.invalid', netbird_ingress_proxy_ip='172.30.80.2',
                netbird_control_plane_secrets=secrets))
            original = (root / 'config.yaml').read_bytes()
            for version in dict.fromkeys(['0.82.0', DEFAULTS['netbird_version']]):
                name = 'netbird-image-fixture-' + uuid.uuid4().hex[:10]
                try:
                    subprocess.run(['docker', 'run', '-d', '--name', name, '--network', 'none',
                        # Fixture-only: no geolocation database download or external network.
                        '-e', 'NB_DISABLE_GEOLOCATION=true',
                        '--user', f'{os.getuid()}:{os.getgid()}',
                        '-v', str(root / 'config.yaml') + ':/etc/netbird/config.yaml:ro',
                        '-v', str(root / 'data') + ':/var/lib/netbird',
                        'netbirdio/netbird-server:' + version],
                        capture_output=True, check=True, timeout=180)
                    for _ in range(60):
                        discovery = subprocess.run(['docker', 'exec', name, 'bash', '-c',
                            "exec 3<>/dev/tcp/127.0.0.1/80; "
                            "printf 'GET /oauth2/.well-known/openid-configuration HTTP/1.0\\r\\n"
                            "Host: vpn.example.invalid\\r\\n\\r\\n' >&3; cat <&3"],
                            capture_output=True, text=True, timeout=5)
                        if '200 OK' in discovery.stdout:
                            break
                        time.sleep(.5)
                    else:
                        logs = subprocess.run(['docker', 'logs', name], capture_output=True, text=True, timeout=10)
                        self.fail('Server ' + version + ' failed discovery: ' + logs.stdout + logs.stderr)
                    body = discovery.stdout.split('\n\n', 1)[1]
                    self.assertEqual(json.loads(body)['issuer'], 'https://vpn.example.invalid/oauth2')
                    self.assertTrue((root / 'data/store.db').is_file())
                    self.assertEqual((root / 'config.yaml').read_bytes(), original)
                finally:
                    subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=30)
                if version == '0.82.0':
                    with sqlite3.connect(root / 'data/store.db') as db:
                        db.execute("INSERT INTO peers (id, account_id, key, ip, name, "
                                   "peer_status_connected, peer_status_login_expired) "
                                   "VALUES (?, ?, ?, ?, ?, 0, 1)",
                                   ('fixture-peer', 'fixture-account', 'fixture-public-key',
                                    '"100.90.0.10"', 'retained-peer'))
                else:
                    with sqlite3.connect(root / 'data/store.db') as db:
                        self.assertEqual(db.execute('SELECT id, key, name FROM peers').fetchall(),
                            [('fixture-peer', 'fixture-public-key', 'retained-peer')])
                        columns = {row[1] for row in db.execute('PRAGMA table_info(peers)')}
                        self.assertIn('meta_system_hardware_uuid', columns)
                        self.assertEqual(db.execute('SELECT peer_status_login_expired FROM peers').fetchone(), (1,))
                        db.execute("UPDATE peer_connections SET instance_id='saved-instance', session_started_at=42 "
                                   "WHERE peer_id='fixture-peer'")
                        self.assertEqual(db.execute('SELECT count(*) FROM peer_connections').fetchone(), (1,))
                    from test_host_recovery import restore
                    with patch.dict(restore.PROJECTS, {'netbird': ['fixture-netbird']}), \
                         patch.object(restore, 'run', return_value=b''):
                        self.assertEqual(restore.reset_peer_connections(root / 'data/store.db'), 1)
                        self.assertEqual(restore.reset_peer_connections(root / 'data/store.db'), 0)
                    with sqlite3.connect(root / 'data/store.db') as db:
                        self.assertEqual(db.execute('SELECT instance_id, session_started_at FROM peer_connections').fetchone(),
                                         (None, 43))
                        self.assertEqual(db.execute('SELECT peer_status_login_expired FROM peers').fetchone(), (1,))
