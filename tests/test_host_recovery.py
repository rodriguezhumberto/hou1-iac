"""Replacement-host guards use synthetic identities, source and certificates."""
import importlib.util
import base64
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import yaml

from helpers import guard_play, run_plays
import test_recovery_drill as drill_tests

FILES = Path(__file__).resolve().parents[1] / 'ansible/playbooks/roles/host_recovery/files'


def load(name):
    spec = importlib.util.spec_from_file_location('host_recovery_' + name, FILES / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prepare = load('prepare')
restore = load('restore')


def inputs():
    return dict(id='fixture-01', environment='test', staff_revision='a' * 40,
                test_suffix='vps-test.example.invalid', netbird_subnet='100.91.0.0/16', server_ip='100.91.0.10',
                bootstrap_cidr='8.8.8.8/32', runtime_age_path='/root/.config/sops/age/fixture-test.key',
                deny_cidrs=['192.0.2.0/24'], test_addresses=['198.51.100.10'],
                allow_local_cidrs=['100.91.0.0/16'], allow_update_cidrs=[],
                deployment=dict(paths=dict(app='/opt/site-test', auth='/opt/hou1-authentik/test',
                    auth_data='/var/lib/hou1-authentik/test', netbird='/opt/hou1-netbird', cms='/var/lib/site/test/cms'),
                    projects=dict(app='site-test', auth='hou1-authentik-test', netbird='hou1-netbird-test'),
                    networks=dict(auth='hou1-authentik-test', netbird='hou1-netbird-ingress', subnet='172.30.80.0/29',
                                  dynamic_range='172.30.80.4/30', proxy_ip='172.30.80.2')),
                origins=dict(auth='https://auth-test.vps-test.example.invalid', staff='https://staff-test.vps-test.example.invalid',
                             public='https://test.vps-test.example.invalid', netbird='https://netbird-test.vps-test.example.invalid'),
                hostnames=['auth-test.vps-test.example.invalid', 'staff-test.vps-test.example.invalid',
                           'test.vps-test.example.invalid', 'netbird-test.vps-test.example.invalid'])


def lock():
    return {name: repository + '@sha256:' + 'b' * 64 for name, repository in prepare.REPOSITORIES.items()}


class HostRecoveryPreparationTest(unittest.TestCase):
    def test_resolver_unlock_skips_normal_files_and_propagates_failures(self):
        task = yaml.safe_load((FILES.parents[1] / 'common/tasks/main.yml').read_text())[1]
        self.assertNotIn('ignore_errors', task)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            marker = root / 'unlock-attempted'
            # Exercise the production conditions without changing host attributes.
            probe = {**task, 'ansible.builtin.command': {
                'argv': ['python3', '-c', 'from pathlib import Path; import sys; Path(sys.argv[1]).touch(); sys.exit(1)', str(marker)]}}
            probe.pop('ansible.builtin.file')
            scenarios = [{'isreg': True, 'attributes': []},
                         {'isreg': False, 'islnk': True}, {}]
            plays = [dict(variables={'hou1_resolver_stat': {'stat': stat}}, tasks=[probe]) for stat in scenarios]
            result = run_plays(plays)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse(marker.exists())
            later = root / 'deployment-continued'
            result = run_plays([dict(variables={'hou1_resolver_stat': {
                'stat': {'isreg': True, 'attributes': ['immutable']}}}, tasks=[probe, {
                    'ansible.builtin.file': {'path': str(later), 'state': 'touch'}}])])
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(marker.exists())
            self.assertFalse(later.exists())

    def test_controller_refresh_is_explicit_and_failure_stops_handoff(self):
        tasks = [{'ansible.builtin.include_tasks': str(FILES.parent / 'tasks/refresh-management.yml')}]
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'refreshed'
            command = ['python3', '-c', 'from pathlib import Path; import sys; Path(sys.argv[1]).touch()', str(marker)]
            result = run_plays([dict(variables={'cms_environment': 'test', 'host_recovery_management_refresh_argv': command}, tasks=tasks)])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(marker.exists())
            plays = [guard_play({'cms_environment': 'test', 'host_recovery_management_refresh_argv': value}, tasks,
                                'Validate the optional dedicated controller VPN reconnect command')
                     for value in ['shell command', [], ['valid', 7]]]
            result = run_plays(plays)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            marker.unlink()
            result = run_plays([dict(variables={'cms_environment': 'test', 'host_recovery_management_refresh_argv': ['false']}, tasks=tasks + [
                {'ansible.builtin.file': {'path': str(marker), 'state': 'touch'}},
            ])])
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(marker.exists())

    def values(self):
        cfg = inputs()
        metadata = dict(environment='test', staff_revision=cfg['staff_revision'], recovery_files=[cfg['runtime_age_path']])
        app = dict(staff_vpn_subnet=cfg['netbird_subnet'], HOU1_VPN_IP='100.91.0.10',
                   STAFF_OIDC_ISSUER='https://auth-test.' + cfg['test_suffix'] + '/application/o/staff/',
                   STAFF_OIDC_REDIRECT_URI='https://staff-test.' + cfg['test_suffix'] + '/api/staff/oidc/callback',
                   PUBLIC_SITE_ORIGIN='https://test.' + cfg['test_suffix'])
        vpn = {'server': {'exposedAddress': 'https://netbird-test.' + cfg['test_suffix'] + ':443', 'disableGeoliteUpdate': True,
                          'authSecret': base64.b64encode(b'r' * 32).decode(),
                          'store': {'encryptionKey': base64.b64encode(b's' * 32).decode()},
                          'auth': {'sessionCookieEncryptionKey': base64.b64encode(b'c' * 32).decode()}}}
        return cfg, metadata, lock(), app, vpn

    def test_original_netbird_secrets_roundtrip_and_legacy_reconstruction(self):
        from jinja2 import Environment, StrictUndefined
        _, _, _, _, vpn = self.values()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # Legacy captures retain all three original keys in config.yaml.
            values = prepare.netbird_secrets(vpn, root)
            self.assertEqual(values, dict(relay_auth_secret=vpn['server']['authSecret'],
                store_encryption_key=vpn['server']['store']['encryptionKey'],
                cookie_encryption_key=vpn['server']['auth']['sessionCookieEncryptionKey']))
            saved = root / 'secrets.json'
            saved.write_text(json.dumps(values))
            self.assertEqual(prepare.netbird_secrets(vpn, root), values)
            # The maintained reconciliation template consumes the restored values
            # without rotating keys. Compare its encryption fields end to end.
            template = (FILES.parents[1] / 'netbird_control_plane/templates/config.yaml.j2').read_text()
            engine = Environment(undefined=StrictUndefined)
            engine.filters['to_json'] = json.dumps
            rendered = engine.from_string(template).render(
                netbird_control_plane_secrets=json.loads(saved.read_text()),
                netbird_domain='vpn.example.invalid', netbird_ingress_proxy_ip='172.30.80.2')
            reconciled = yaml.safe_load(rendered)
            self.assertEqual(prepare.netbird_secrets(reconciled, root), values)
            for invalid in [{**values, 'store_encryption_key': base64.b64encode(b'x' * 32).decode()},
                            {**values, 'extra': 'unrecognized'}]:
                saved.write_text(json.dumps(invalid))
                with self.assertRaisesRegex(ValueError, 'disagree'):
                    prepare.netbird_secrets(vpn, root)
            saved.unlink()
            for config in [{}, {'server': {}}, {'server': {**vpn['server'], 'authSecret': 'invalid'}}]:
                with self.assertRaises(ValueError): prepare.netbird_secrets(config, root)
            saved.symlink_to(root / 'absent')
            with self.assertRaises(ValueError): prepare.netbird_secrets(vpn, root)

    def test_legacy_prepare_bundles_private_original_secrets_for_guest_install(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cfg, payload, bundle, images = self.fixture(root)
            original = yaml.safe_load((payload / 'netbird-files/config.yaml').read_text())
            prepare.prepare(cfg, payload, bundle, images, root / 'prepared')
            secret_file = root / 'prepared/netbird-secrets.json'
            self.assertEqual(secret_file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(secret_file.read_text()), prepare.netbird_secrets(original, payload / 'netbird-files'))
            with tarfile.open(root / 'prepared/bundle.tar') as archive:
                self.assertEqual(json.load(archive.extractfile('netbird-secrets.json')), json.loads(secret_file.read_text()))

    def test_raw_urls_image_locks_and_runtime_key_scope(self):
        cfg, metadata, images, app, vpn = self.values()
        self.assertEqual(prepare.validate(cfg, metadata, images, app, vpn)['netbird'],
                         'https://netbird-test.' + cfg['test_suffix'])
        for key, value in [('environment', 'prod'), ('staff_revision', 'main'),
                           ('runtime_age_path', '/root/.ssh/id_ed25519'), ('netbird_subnet', '100.90.0.0/16'),
                           ('bootstrap_cidr', '0.0.0.0/0'), ('test_suffix', 'example.com')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                prepare.validate({**cfg, key: value}, metadata, images, app, vpn)
        for bad in ['postgres:16.6-alpine', 'foreign.invalid/postgres@sha256:' + 'b' * 64]:
            with self.subTest(image=bad), self.assertRaises(ValueError):
                prepare.validate(cfg, metadata, {**images, 'postgresql': bad}, app, vpn)
        with self.assertRaises(ValueError):
            prepare.validate(cfg, metadata, images, {**app, 'STAFF_OIDC_ISSUER': 'https://auth.example.invalid'}, vpn)

    def test_rehearsal_recovery_still_requires_offline_geolocation_startup(self):
        cfg, metadata, images, app, vpn = self.values()
        for setting in [None, False, 'true']:
            candidate = {'server': {'exposedAddress': vpn['server']['exposedAddress']}}
            if setting is not None:
                candidate['server']['disableGeoliteUpdate'] = setting
            with self.subTest(setting=setting), self.assertRaisesRegex(ValueError, 'offline geolocation'):
                prepare.validate(cfg, metadata, images, app, candidate)
        self.assertEqual(prepare.validate(cfg, metadata, images, app, vpn)['netbird'], cfg['origins']['netbird'])

    def test_quarantine_accepts_a_lan_bootstrap_source_only_for_test(self):
        cfg, metadata, images, app, vpn = self.values()
        local = {**cfg, 'quarantine': True, 'bootstrap_cidr': '192.168.50.20/32',
                 'deny_cidrs': [], 'test_addresses': []}
        self.assertEqual(prepare.validate(local, metadata, images, app, vpn), cfg['origins'])
        for change in ({'quarantine': False}, {'quarantine': 'true'}, {'environment': 'production'},
                       {'bootstrap_cidr': '192.168.50.0/24'}, {'bootstrap_cidr': '127.0.0.1/32'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                prepare.validate({**local, **change}, metadata, images, app, vpn)

    def test_lan_bootstrap_requires_one_test_controller_and_normal_isolation(self):
        cfg, metadata, images, app, vpn = self.values()
        for quarantine in [False, True]:
            for source in ['10.20.30.40/32', '172.20.10.2/32', '192.168.50.20/32']:
                with self.subTest(quarantine=quarantine, source=source):
                    self.assertEqual(prepare.validate({**cfg, 'quarantine': quarantine,
                        'bootstrap_cidr': source}, metadata, images, app, vpn), cfg['origins'])
            for source in ['192.168.50.0/24', '127.0.0.1/32', '169.254.1.2/32',
                           '100.91.0.2/32', '192.0.2.1/32', '0.0.0.0/32', '::1/128']:
                with self.subTest(quarantine=quarantine, source=source), self.assertRaises(ValueError):
                    prepare.validate({**cfg, 'quarantine': quarantine,
                        'bootstrap_cidr': source}, metadata, images, app, vpn)
        for missing in ['deny_cidrs', 'test_addresses']:
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'production isolation'):
                prepare.validate({**cfg, 'bootstrap_cidr': '192.168.50.20/32', missing: []},
                                 metadata, images, app, vpn)

    def test_standard_host_runtime_identity_must_match_the_saved_path(self):
        cfg, metadata, images, app, vpn = self.values()
        cfg['runtime_age_path'] = '/root/.config/sops/age/keys.txt'
        with self.assertRaisesRegex(ValueError, 'host-only runtime key'):
            prepare.validate(cfg, metadata, images, app, vpn)
        metadata['recovery_files'] = [cfg['runtime_age_path']]
        self.assertEqual(prepare.validate(cfg, metadata, images, app, vpn), cfg['origins'])

    def modern_ingress(self, cfg, payload):
        application = cfg['deployment']['projects']['app'] + '-application'
        webfile = payload / 'app-config/docker-compose.yml'
        web = yaml.safe_load(webfile.read_text())
        web['networks'] = {'app-network': {'driver': 'bridge'}}
        for service in web['services'].values():
            service['networks'] = ['app-network']
        webfile.write_text(yaml.safe_dump(web))
        networks = cfg['deployment']['networks']
        override = {'networks': {'app-network': {'external': True, 'name': application},
                    'authentik-ingress': {'external': True, 'name': networks['auth']},
                    'netbird-ingress': {'external': True, 'name': networks['netbird']}},
                    'services': {'nginx': {'profiles': ['integrated-ingress-disabled'],
                        'stop_signal': 'SIGQUIT', 'stop_grace_period': '30s',
                        'networks': {'app-network': {}, 'authentik-ingress': {},
                                     'netbird-ingress': {'ipv4_address': networks['proxy_ip']}}}}}
        (payload / 'app-config/docker-compose.override.yml').write_text(yaml.safe_dump(override))
        return override

    def test_saved_independent_ingress_reactivates_only_the_cold_listener(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); cfg, payload, bundle, images = self.fixture(root)
            override = self.modern_ingress(cfg, payload)
            original = (payload / 'app-config/docker-compose.override.yml').read_bytes()
            prepare.prepare(cfg, payload, bundle, images, root / 'prepared')
            restored = json.loads((root / 'prepared/app.override.json').read_text())
            self.assertNotIn('profiles', restored['services']['nginx'])
            self.assertEqual(restored['services']['nginx']['stop_signal'], 'SIGQUIT')
            web = json.loads((root / 'prepared/app.compose.json').read_text())
            self.assertEqual(web['networks']['app-network'], override['networks']['app-network'])
            self.assertEqual((payload / 'app-config/docker-compose.override.yml').read_bytes(), original)
            for key, value in [('profiles', ['unexpected']), ('stop_signal', 'SIGKILL'),
                               ('stop_grace_period', '1s')]:
                override['services']['nginx'][key] = value
                (payload / 'app-config/docker-compose.override.yml').write_text(yaml.safe_dump(override))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    prepare.prepare(cfg, payload, bundle, images, root / ('reject-' + key))
                override = self.modern_ingress(cfg, payload)

    def test_quarantined_render_is_internal_and_keeps_local_issuer_resolution(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); cfg, payload, bundle, images = self.fixture(root)
            self.modern_ingress(cfg, payload)
            cfg.update(quarantine=True, bootstrap_cidr='192.168.50.20/32', deny_cidrs=[], test_addresses=[])
            prepare.prepare(cfg, payload, bundle, images, root / 'prepared')
            for name in ['auth.compose.json', 'netbird.compose.json', 'app.compose.json', 'app.override.json']:
                config = json.loads((root / 'prepared' / name).read_text())
                for network in config.get('networks', {}).values():
                    if not network.get('external'):
                        self.assertTrue(network['internal'])
            override = json.loads((root / 'prepared/app.override.json').read_text())
            for options in override['services']['nginx']['networks'].values():
                self.assertEqual(options['aliases'], sorted(cfg['hostnames']))
            with tarfile.open(root / 'prepared/bundle.tar') as archive:
                self.assertIn('app.override.json', archive.getnames())

    def fixture(self, root):
        payload = drill_tests.RecoveryPreparationTest().fixture(root / 'payload')
        cfg, metadata, images, app, vpn = self.values()
        repository = root / 'source'
        repository.mkdir()
        subprocess.run(['git', 'init', '-b', 'recovery', str(repository)], capture_output=True, check=True)
        (repository / 'astro-app').mkdir()
        (repository / 'astro-app/Dockerfile').write_text('FROM node:24.22.2 AS builder\nFROM node:24.22.2 AS runtime\n')
        subprocess.run(['git', '-C', str(repository), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(repository), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '-m', 'synthetic fixture'], capture_output=True, check=True)
        cfg['staff_revision'] = metadata['staff_revision'] = subprocess.check_output(
            ['git', '-C', str(repository), 'rev-parse', 'HEAD'], text=True).strip()
        bundle = root / 'source.bundle'
        subprocess.run(['git', '-C', str(repository), 'bundle', 'create', str(bundle), 'recovery'], capture_output=True, check=True)
        (payload / 'recovery.json').write_text(json.dumps(metadata))
        with (payload / 'app-config/.env').open('a') as out:
            for key, value in dict(staff_vpn_subnet='100.91.0.0/16', HOU1_VPN_IP='100.91.0.10',
                                   PRIMARY_HOSTNAMES='test.' + cfg['test_suffix'], SECONDARY_HOSTNAMES='test.' + cfg['test_suffix'],
                                   STAFF_HOSTNAME='staff-test.' + cfg['test_suffix'], PRIMARY_CERT_DIR='shared',
                                   SECONDARY_CERT_DIR='shared', STAFF_CERT_DIR='shared').items():
                out.write(key + '=' + value + '\n')
        (payload / 'netbird-files/config.yaml').write_text(yaml.safe_dump(vpn))
        (payload / 'netbird-files/compose.yaml').write_text(yaml.safe_dump({'services': {
            'netbird-server': {'image': 'netbirdio/netbird-server:0.82.0', 'ports': ['3478:3478/udp']},
            'dashboard': {'image': 'netbirdio/dashboard:v2.96.0'}}}))
        auth = yaml.safe_load((payload / 'authentik/compose.yaml').read_text())
        for service in auth['services'].values():
            service.pop('ports')
        (payload / 'authentik/compose.yaml').write_text(yaml.safe_dump(auth))
        app = yaml.safe_load((payload / 'app-config/docker-compose.yml').read_text())
        app['services']['astro-app']['build'] = {'context': '.'}
        app['services']['nginx'] = {'image': 'nginx:1.28.0-alpine', 'ports': ['80:80', '443:443']}
        app['services']['uptime-kuma'] = {'image': 'fixture'}
        (payload / 'app-config/docker-compose.yml').write_text(yaml.safe_dump(app))
        (payload / 'app-config/docker-compose.override.yml').write_text('services:\n  nginx: {}\n')
        images_file = root / 'images.json'
        images_file.write_text(json.dumps(images))
        return cfg, payload, bundle, images_file

    @unittest.skipUnless(shutil.which('openssl') and shutil.which('git'), 'openssl/git required')
    def test_real_bundle_revision_and_saved_configuration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cfg, payload, bundle, images = self.fixture(root)
            output = root / 'stage'
            report = prepare.prepare(cfg, payload, bundle, images, output)
            self.assertTrue(report['prepared'])
            web = json.loads((output / 'app.compose.json').read_text())
            self.assertNotIn('build', web['services']['astro-app'])
            self.assertEqual(web['services']['astro-app']['image'], 'hou1-restored-staff:' + cfg['staff_revision'])
            self.assertIn('HOST=0.0.0.0', web['services']['astro-app']['environment'])
            self.assertIn('FROM node@sha256:', (output / 'Dockerfile.recovery').read_text())
            self.assertIn('deny all;', (output / 'authentik.conf').read_text())
            self.assertIn('location = /api/setup', (output / 'netbird.conf').read_text())
            with tarfile.open(output / 'bundle.tar') as archive:
                self.assertIn('staff.bundle', archive.getnames())
                self.assertIn('payload/app-config/.env', archive.getnames())
            bad = yaml.safe_load((payload / 'app-config/docker-compose.override.yml').read_text())
            bad['services']['nginx']['volumes'] = ['/var/run/docker.sock:/socket']
            (payload / 'app-config/docker-compose.override.yml').write_text(yaml.safe_dump(bad))
            with self.assertRaises(ValueError):
                prepare.prepare(cfg, payload, bundle, images, root / 'escaped')
            self.assertFalse((root / 'escaped').exists())

    def test_saved_stack_without_retired_monitoring_and_unknown_services(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cfg, payload, bundle, images = self.fixture(root)
            saved = payload / 'app-config/docker-compose.yml'
            app = yaml.safe_load(saved.read_text())
            del app['services']['uptime-kuma']
            app['volumes'] = {'uptime-kuma-data': {}}
            saved.write_text(yaml.safe_dump(app))
            output = root / 'without-monitoring'
            self.assertTrue(prepare.prepare(cfg, payload, bundle, images, output)['prepared'])
            rendered = json.loads((output / 'app.compose.json').read_text())
            self.assertEqual(set(rendered['services']), {'astro-app', 'nginx'})
            self.assertIn('uptime-kuma-data', rendered['volumes'])
            app['services']['unexpected'] = {'image': 'fixture'}
            saved.write_text(yaml.safe_dump(app))
            rejected = root / 'unexpected'
            with self.assertRaises(ValueError):
                prepare.prepare(cfg, payload, bundle, images, rejected)
            self.assertFalse(rejected.exists())

    def test_stable_netbird_releases_restore_with_the_locked_image(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cfg, payload, bundle, images = self.fixture(root)
            saved = payload / 'netbird-files/compose.yaml'
            vpn = yaml.safe_load(saved.read_text())
            for version in ('0.84.0', '0.84.1', '0.85.0'):
                with self.subTest(version=version):
                    vpn['services']['netbird-server']['image'] = 'netbirdio/netbird-server:' + version
                    saved.write_text(yaml.safe_dump(vpn))
                    output = root / version
                    self.assertTrue(prepare.prepare(cfg, payload, bundle, images, output)['prepared'])
                    self.assertEqual(json.loads((output / 'netbird.compose.json').read_text())[
                        'services']['netbird-server']['image'], json.loads(images.read_text())['netbird-server'])
                    self.assertEqual(yaml.safe_load(saved.read_text()), vpn)

    def test_recovery_of_a_restored_netbird_requires_the_exact_locked_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cfg, payload, bundle, images = self.fixture(root)
            saved = payload / 'netbird-files/compose.yaml'
            vpn = yaml.safe_load(saved.read_text())
            pinned = json.loads(images.read_text())['netbird-server']
            vpn['services']['netbird-server']['image'] = pinned
            saved.write_text(yaml.safe_dump(vpn))
            output = root / 'pinned'
            self.assertTrue(prepare.prepare(cfg, payload, bundle, images, output)['prepared'])
            self.assertEqual(json.loads((output / 'netbird.compose.json').read_text())[
                'services']['netbird-server']['image'], pinned)
            for index, image in enumerate([
                'netbirdio/netbird-server@sha256:' + 'c' * 64,
                'foreign.invalid/netbird-server@sha256:' + 'b' * 64,
                'foreign.invalid/netbird-server:0.85.0',
                'netbirdio/netbird-server:0.83.0',
                'netbirdio/netbird-server:0.85.0-rc.1',
                'netbirdio/netbird-server:latest',
            ]):
                with self.subTest(image=image):
                    vpn['services']['netbird-server']['image'] = image
                    saved.write_text(yaml.safe_dump(vpn))
                    rejected = root / ('rejected-' + str(index))
                    with self.assertRaises(ValueError):
                        prepare.prepare(cfg, payload, bundle, images, rejected)
                    self.assertFalse(rejected.exists())

    def test_publication_starts_dns_before_controller_refresh_and_private_ssh(self):
        play = {'tasks': yaml.safe_load((FILES.parent / 'tasks/publish.yml').read_text())}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resolver, refreshed, cutover = [root / name for name in ['resolver', 'refreshed', 'cutover']]
            tasks = []
            for task in play['tasks']:
                role = task.get('ansible.builtin.include_role', {}).get('name')
                if role == 'netbird_dns':
                    tasks.append({'ansible.builtin.file': {'path': str(resolver), 'state': 'touch'}})
                elif task.get('ansible.builtin.include_tasks') == 'roles/host_recovery/tasks/refresh-management.yml':
                    tasks.append({'ansible.builtin.include_tasks': str(FILES.parent / 'tasks/refresh-management.yml')})
                elif role == 'security':
                    tasks.append({'ansible.builtin.command': {'argv': ['python3', '-c',
                        'from pathlib import Path; import sys; assert Path(sys.argv[1]).is_file(); Path(sys.argv[2]).touch()',
                        str(refreshed), str(cutover)]}})
            self.assertEqual(len(tasks), 3)
            command = ['python3', '-c',
                       'from pathlib import Path; import sys; assert Path(sys.argv[1]).is_file(); Path(sys.argv[2]).touch()',
                       str(resolver), str(refreshed)]
            result = run_plays([dict(variables={'cms_environment': 'test', 'host_recovery_management_refresh_argv': command}, tasks=tasks)])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(cutover.is_file())

    def test_live_inventory_and_missing_console_are_refused(self):
        plays = yaml.safe_load((FILES.parents[2] / 'restore-test-host.yml').read_text())
        guard = next(task for task in plays[0]['pre_tasks'] if task.get('name') ==
                     'Require the selected fresh Debian test host and independent HOU4 console')
        version_guard = next(task for task in plays[0]['pre_tasks'] if task.get('name') ==
                             'Validate the shared NetBird version before recovery')
        variables = dict(cms_environment='test', node_bootstrap=True, ansible_host='198.51.100.10',
                         test_vps_public_ip='198.51.100.10', ansible_facts={'distribution': 'Debian', 'distribution_major_version': '12', 'architecture': 'x86_64'},
                         host_recovery_console_confirmed=True, host_recovery_id='fixture-01',
                         app_directory='/opt/pearlandpaws-test', authentik_environment='test', netbird_version='0.82.0')
        inventory = {'all': {'children': {'isolated_test_vps': {'hosts': {'fixture': {}}}}}}
        scenarios = [({}, None), ({'netbird_version': '0.85.0'}, None),
                     ({'netbird_version': 'latest'}, 'Require a stable NetBird release supported by the playbooks'),
                     ({'node_bootstrap': False}, guard['name']), ({'cms_environment': 'prod'}, guard['name']),
                     ({'host_recovery_console_confirmed': False}, guard['name'])]
        tests = [dict(guard_play({**variables, **changes}, [guard, version_guard], expected), hosts='fixture')
                 for changes, expected in scenarios]
        result = run_plays(tests, inventory_source=inventory)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_lost_peer_guard_refuses_live_or_different_devices(self):
        tasks = yaml.safe_load((FILES.parent / 'tasks/peer-retirement.yml').read_text())
        guard = next(task for task in tasks if task['name'] == 'Refuse another device or a connected peer')
        peer = dict(id='lost-hou1', name='fixture-host', ip='100.91.0.10', connected=False)
        variables = dict(host_recovery_lost_peer_id=peer['id'], host_recovery_lost_peer_name=peer['name'], netbird_ip=peer['ip'])
        scenarios = [{}, {'connected': True}, {'id': 'different'}, {'ip': '100.91.0.22'}]
        plays = [guard_play({**variables, 'host_recovery_old_peer': {'status': 200, 'json': {**peer, **change}}},
                            [guard], guard['name'] if change else None) for change in scenarios]
        result = run_plays(plays)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class HostRecoveryRuntimeTest(unittest.TestCase):
    def test_guest_netbird_install_preserves_keys_with_private_reconciliation_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'saved'; source.mkdir()
            (source / 'data').mkdir(); (source / 'data/state.db').write_bytes(b'synthetic database')
            server = HostRecoveryPreparationTest().values()[-1]
            (source / 'config.yaml').write_text(yaml.safe_dump(server))
            secrets_file = root / 'netbird-secrets.json'
            values = prepare.netbird_secrets(server, source)
            secrets_file.write_text(json.dumps(values))
            with patch.object(restore.os, 'chown') as chown:
                restore.copy_netbird(source, root / 'installed', secrets_file)
            restored = root / 'installed'
            self.assertEqual(json.loads((restored / 'secrets.json').read_text()), values)
            self.assertEqual((restored / 'secrets.json').stat().st_mode & 0o777, 0o600)
            self.assertEqual((restored / 'data/state.db').read_bytes(), b'synthetic database')
            self.assertEqual(prepare.netbird_secrets(yaml.safe_load((restored / 'config.yaml').read_text()), restored), values)
            self.assertIn(unittest.mock.call(restored / 'secrets.json', 0, 0), chown.call_args_list)
            # Run the maintained reconciliation guard/load path against the
            # installed state. The absent generator must be skipped via creates.
            from helpers import run_plays
            tasks = yaml.safe_load((FILES.parents[1] / 'netbird_control_plane/tasks/main.yml').read_text())
            names = {'Check for persistent encryption secrets', 'Check for existing server data',
                     'Never regenerate encryption keys for existing server data',
                     'Generate persistent random encryption secrets only once',
                     'Load persistent encryption secrets', 'Decode persistent encryption secrets',
                     'Validate the persistent encryption key format before starting the server'}
            selected = [task for task in tasks if task['name'] in names]
            selected.append({'ansible.builtin.assert': {
                'that': 'netbird_control_plane_secrets == expected_original_keys'}})
            result = run_plays([{'variables': {'netbird_control_plane_directory': str(restored),
                                              'expected_original_keys': values}, 'tasks': selected}])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads((restored / 'secrets.json').read_text()), values)

    def test_recovery_override_retains_standard_ownership_without_changing_compose(self):
        spec = importlib.util.spec_from_file_location('recovery_compose_filter', FILES.parents[2] / 'filter_plugins/app_compose.py')
        filters = importlib.util.module_from_spec(spec); spec.loader.exec_module(filters)
        config = {'services': {'nginx': {'stop_signal': 'SIGQUIT', 'networks': {'app-network': {}}}},
                  'networks': {'app-network': {'name': 'site-test-application', 'external': True}}}
        text = restore.managed_override(config)
        self.assertTrue(text.startswith('# Managed by hou1-iac.'))
        self.assertIn('# Generated app_compose SHA256: ' + filters.fingerprint(config), text)
        self.assertEqual(yaml.safe_load(text), config)
        self.assertEqual(filters.migration_errors(text, {}), [])
        changed = text.replace('site-test-application', 'unreviewed-network')
        self.assertTrue(filters.migration_errors(changed, {}))

    def test_quarantined_entrypoint_rejects_publication_without_failure_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'fixture-01'
            root.mkdir()
            cfg = {**inputs(), 'quarantine': True}
            (root / 'request.json').write_text(json.dumps(cfg))
            report = root / 'restore-report.json'
            report.write_text('{"passed":true,"quarantine":true}')
            before = {path.name: path.read_bytes() for path in root.iterdir()}
            with patch.object(restore, 'ROOT', root), patch.object(restore, 'RECOVERY_BASE', root.parent), \
                 patch.object(restore, 'configure') as configure, patch.object(restore, 'dc') as dc:
                with self.assertRaisesRegex(ValueError, 'cannot be published'):
                    restore.main('publish')
                configure.assert_not_called()
                dc.assert_not_called()
            self.assertEqual({path.name: path.read_bytes() for path in root.iterdir()}, before)

    def test_quarantined_copy_refuses_publication_before_reading_or_mutating_state(self):
        with patch.object(restore, 'run') as run, patch.object(restore, 'dc') as dc:
            with self.assertRaisesRegex(ValueError, 'cannot be published'):
                restore.publish({'quarantine': True})
            run.assert_not_called(); dc.assert_not_called()

    def test_quarantine_verifies_actual_networks_and_loopback_bindings(self):
        container = {'State': {'Running': True, 'Health': {'Status': 'healthy'}},
                     'HostConfig': {'NetworkMode': 'net', 'Privileged': False,
                        'PortBindings': {'443/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '443'}]}},
                     'NetworkSettings': {'Networks': {'net': {'NetworkID': 'netid'}}}}
        projects = {'app': ('app', Path('/fixture/app'))}
        networks = [{'Internal': True, 'Containers': {'containerid': {}}}]
        with patch.object(restore, 'PROJECTS', projects), patch.object(restore, 'dc', return_value=b'containerid\n'):
            with patch.object(restore, 'run', side_effect=[json.dumps([container]).encode(), json.dumps(networks).encode()]):
                restore.verify_quarantine({'quarantine': True})
            for bad in [{'Internal': False, 'Containers': {'containerid': {}}},
                        {'Internal': True, 'Containers': {'other-container': {}}}]:
                with self.subTest(network=bad), patch.object(restore, 'run', side_effect=[
                        json.dumps([container]).encode(), json.dumps([bad]).encode()]):
                    with self.assertRaises(ValueError):
                        restore.verify_quarantine({'quarantine': True})
            container['HostConfig']['PortBindings']['443/tcp'][0]['HostIp'] = '0.0.0.0'
            with patch.object(restore, 'run', return_value=json.dumps([container]).encode()):
                with self.assertRaisesRegex(ValueError, 'loopback'):
                    restore.verify_quarantine({'quarantine': True})
            container['HostConfig']['PortBindings']['443/tcp'][0]['HostIp'] = '127.0.0.1'
            for state in [{'Running': False}, {'Running': True, 'Health': {'Status': 'unhealthy'}},
                          {'Running': True, 'Health': {'Status': 'starting'}}]:
                container['State'] = state
                with self.subTest(state=state), patch.object(restore, 'run', return_value=json.dumps([container]).encode()):
                    with self.assertRaisesRegex(ValueError, 'not ready'):
                        restore.verify_quarantine({'quarantine': True})
    def setUp(self):
        restore.configure(inputs())

    def test_publication_validates_both_baselines_before_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'restore-report.json').write_text('{"passed":true}')
            projects = {key: (key, root / key) for key in ['netbird', 'app']}
            for name, (_, path) in projects.items():
                path.mkdir()
                file = path / ('docker-compose.yml' if name == 'app' else 'compose.yaml')
                value = {'services': {'nginx' if name == 'app' else 'netbird-server': {
                    'ports': ['443:443'] if name == 'app' else ['127.0.0.1:3478:3478/udp']}}}
                file.write_text(json.dumps(value))
            before = (root / 'netbird/compose.yaml').read_bytes()
            with patch.object(restore, 'ROOT', root), patch.object(restore, 'PROJECTS', projects), \
                 patch.object(restore, 'run') as run, patch.object(restore, 'dc') as dc:
                with self.assertRaises(ValueError):
                    restore.publish(inputs())
                run.assert_not_called()
                dc.assert_not_called()
            self.assertEqual((root / 'netbird/compose.yaml').read_bytes(), before)

    def test_existing_roots_and_symlinks_cannot_be_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            restore.paths_absent([root / 'new'])
            for path in [root, root / 'broken-link']:
                if path != root:
                    path.symlink_to(root / 'absent')
                with self.assertRaises(ValueError):
                    restore.paths_absent([path])
            with self.assertRaises(ValueError):
                restore.paths_absent([root / 'broken-link/nested'])

    def test_public_ports_held_on_loopback(self):
        configs = {'netbird': {'services': {'netbird-server': {'ports': ['3478:3478/udp']}}},
                   'app': {'services': {'nginx': {'ports': ['80:80', '443:443']}}}}
        restore.hold_public_ports(configs)
        self.assertEqual(configs['app']['services']['nginx']['ports'], ['127.0.0.1:80:80', '127.0.0.1:443:443'])
        self.assertEqual(configs['netbird']['services']['netbird-server']['ports'], ['127.0.0.1:3478:3478/udp'])

    def test_empty_import_and_revocation_precede_writers(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'payload/authentik').mkdir(parents=True)
            (root / 'payload/authentik/postgresql.sql').write_text('-- synthetic logical dump')
            events = []
            def dc(project, *args, **kwargs):
                events.append((project, args))
                return b''
            with patch.object(restore, 'ROOT', root), patch.object(restore, 'install'), \
                 patch.object(restore, 'dc', side_effect=dc), patch.object(restore, 'wait_database'), \
                 patch.object(restore, 'sql', side_effect=['0', '187']), \
                 patch.object(restore, 'revoke_sessions', side_effect=lambda path: events.append(('revoke', ()))), \
                 patch.object(restore, 'reset_peer_connections', side_effect=lambda path: events.append(('reset-peers', ())) or 2):
                report = restore.restore(inputs())
            imported = next(i for i, event in enumerate(events) if event[1] and event[1][0] == 'exec' and 'psql' in event[1])
            revoked = events.index(('revoke', ()))
            started = next(i for i, event in enumerate(events) if 'authentik-server' in event[1])
            self.assertLess(imported, revoked)
            self.assertLess(revoked, started)
            reset = events.index(('reset-peers', ()))
            netbird_started = next(i for i, event in enumerate(events) if event[0] == 'netbird' and 'up' in event[1])
            self.assertLess(reset, netbird_started)
            self.assertTrue(report['netbird_connection_flags_reset_before_server'])
            self.assertEqual(report['netbird_stale_connections_cleared'], 2)
            self.assertEqual(report['postgres_tables'], 187)
            self.assertFalse(report['identity_bootstrap_run'])
            self.assertFalse(report['cms_seed_run'])

    def test_stale_peer_status_cleared_offline_without_changing_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'store.db'
            with sqlite3.connect(path) as db:
                db.executescript('''CREATE TABLE peers (id TEXT, key TEXT, peer_status_connected INTEGER,
                    peer_status_last_seen TEXT, user_id TEXT);
                    INSERT INTO peers VALUES ('lost', 'key-a', 1, '2026-11-09', 'owner-a');
                    INSERT INTO peers VALUES ('retained', 'key-b', 0, '2026-11-08', 'owner-b');
                    CREATE TABLE group_peers (group_id TEXT, peer_id TEXT);
                    INSERT INTO group_peers VALUES ('admins', 'retained');''')
            with patch.object(restore, 'run', return_value=b'live-server'):
                with self.assertRaises(ValueError):
                    restore.reset_peer_connections(path)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT peer_status_connected FROM peers WHERE id="lost"').fetchone(), (1,))
            with patch.object(restore, 'run', return_value=b''):
                self.assertEqual(restore.reset_peer_connections(path), 1)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT * FROM peers ORDER BY id').fetchall(), [
                    ('lost', 'key-a', 0, '2026-11-09', 'owner-a'),
                    ('retained', 'key-b', 0, '2026-11-08', 'owner-b')])
                self.assertEqual(db.execute('SELECT * FROM group_peers').fetchall(), [('admins', 'retained')])
            with patch.object(restore, 'run', return_value=b''):
                with self.assertRaises(sqlite3.OperationalError):
                    restore.reset_peer_connections(Path(temp) / 'missing.db')
                self.assertFalse((Path(temp) / 'missing.db').exists())

    def test_current_peer_connection_holders_are_released_offline_and_idempotently(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'store.db'
            with sqlite3.connect(path) as db:
                db.executescript("""CREATE TABLE peers (id TEXT, key TEXT, peer_status_connected INTEGER,
                    peer_status_login_expired INTEGER);
                    INSERT INTO peers VALUES ('lost', 'key-a', 1, 1), ('retained', 'key-b', 0, 0);
                    CREATE TABLE peer_connections (peer_id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
                        instance_id TEXT, session_started_at INTEGER NOT NULL DEFAULT 0, last_seen TEXT);
                    INSERT INTO peer_connections VALUES ('lost', 'account', 'saved-instance', 42, '2026-11-09'),
                        ('retained', 'account', 'saved-instance', 93, '2026-11-08'),
                        ('offline', 'account', NULL, 16, '2026-11-07');
                    CREATE TABLE group_peers (group_id TEXT, peer_id TEXT);
                    INSERT INTO group_peers VALUES ('admins', 'retained');""")
            with patch.object(restore, 'run', return_value=b'live-server'):
                with self.assertRaisesRegex(ValueError, 'Stop restored NetBird'):
                    restore.reset_peer_connections(path)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM peer_connections '
                                            'WHERE instance_id IS NOT NULL').fetchone(), (2,))
            with patch.object(restore, 'run', return_value=b''):
                self.assertEqual(restore.reset_peer_connections(path), 2)
                self.assertEqual(restore.reset_peer_connections(path), 0)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT * FROM peers ORDER BY id').fetchall(),
                    [('lost', 'key-a', 0, 1), ('retained', 'key-b', 0, 0)])
                self.assertEqual(db.execute('SELECT * FROM peer_connections ORDER BY peer_id').fetchall(), [
                    ('lost', 'account', None, 43, '2026-11-09'),
                    ('offline', 'account', None, 16, '2026-11-07'),
                    ('retained', 'account', None, 94, '2026-11-08')])
                self.assertEqual(db.execute('SELECT * FROM group_peers').fetchall(), [('admins', 'retained')])

    def test_live_writers_refused_and_real_sqlite_sessions_revoked(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'forms.db'
            with sqlite3.connect(path) as db:
                db.executescript('CREATE TABLE staff_sessions (revoked_at INTEGER); INSERT INTO staff_sessions VALUES (NULL);')
            with patch.object(restore, 'run', return_value=b'writer'), patch.object(restore, 'sql') as sql:
                with self.assertRaises(ValueError):
                    restore.revoke_sessions(path)
                sql.assert_not_called()
            with patch.object(restore, 'run', return_value=b''), patch.object(restore, 'sql', return_value='0'):
                restore.revoke_sessions(path)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM staff_sessions WHERE revoked_at IS NULL').fetchone()[0], 0)

    def test_failure_latches_and_stops_only_recovery_projects(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / inputs()['id']
            root.mkdir()
            (root / 'request.json').write_text(json.dumps(inputs()))
            projects = {name: (name, base) for name in ['auth', 'netbird', 'app']}
            with patch.object(restore, 'ROOT', root), patch.object(restore, 'RECOVERY_BASE', base), \
                 patch.object(restore, 'configure'), patch.object(restore, 'PROJECTS', projects), patch.object(restore, 'restore', side_effect=RuntimeError), \
                 patch.object(restore, 'dc') as dc:
                with self.assertRaises(RuntimeError):
                    restore.main('restore')
                self.assertEqual(dc.call_count, 3)
                self.assertTrue(all(call.args[1] == 'stop' for call in dc.call_args_list))
                with self.assertRaises(ValueError):
                    restore.main('restore')
                self.assertEqual(dc.call_count, 3)


if __name__ == '__main__':
    unittest.main()
