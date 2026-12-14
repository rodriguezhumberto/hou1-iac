"""Upgrade selection, pre-mutation guards, strict restore and cold rollback."""
import ast
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import yaml

from helpers import ROOT, ROLES

ROLE = ROLES / 'authentik'
SPEC = importlib.util.spec_from_file_location('identity_upgrade', ROLE / 'files/upgrade.py')
upgrade = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(upgrade)


class AuthentikUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.project, self.data, self.assets = [self.root / name for name in ('project', 'data', 'assets')]
        for path in (self.project, self.data, self.assets):
            path.mkdir()
        for name in upgrade.PERSISTENT:
            (self.data / name).mkdir()
            (self.data / name / 'original').write_bytes(b'source-state')
        (self.data / 'postgres').mkdir()
        (self.data / 'postgres/PG_VERSION').write_text('16\n')
        (self.data / 'postgres/rows').write_bytes(b'preserved-customer-rows')
        for name in ('login-v2.js', 'login-v3.css', 'logo-v1.png', 'welcome-v1.b64'):
            (self.assets / name).write_bytes(b'new-asset')
        (self.assets / 'flow.html').write_text('{% comment %}Managed extension.{% endcomment %}')
        self.images = upgrade.manifest(ROLE / 'files/upgrade-releases.json')
        self.source = {'name': 'fixture-identity', 'services': {
            'postgresql': {'image': 'postgres:16-alpine', 'environment': {}, 'volumes': [
                {'type': 'bind', 'source': str(self.data / 'postgres'), 'target': '/var/lib/postgresql/data'}]},
            **{name: {'image': self.images['releases'][0], 'networks': {'backend': {}, 'ingress': {}},
                      'volumes': [{'type': 'bind', 'source': str(self.data / 'media'), 'target': '/media'}]}
               for name in ('authentik-server', 'authentik-worker')}},
            'networks': {'backend': {'name': 'fixture-backend', 'internal': True},
                         'ingress': {'external': True, 'name': 'fixture-ingress'}}}
        self.original = (json.dumps(self.source, indent=2) + '\n').encode()
        (self.project / 'compose.yaml').write_bytes(self.original)
        self.subjects = {'users': {'1': ['stable-subject', True]}, 'keys': {'key': ['certificate-hash']}}
        self.commands = []
        self.fail_restore = False
        self.actor = upgrade.Upgrade(self.project, self.data, self.images, self.assets)

    def test_sequence_requires_each_series_and_refuses_database_downgrades(self):
        self.assertEqual(upgrade.plan(self.images, 'ghcr.io/goauthentik/server:2025.10.4', 16),
                         self.images['releases'])
        self.assertEqual(upgrade.plan(self.images, 'ghcr.io/goauthentik/server:2026.2.1', 18),
                         self.images['releases'][2:])
        for source, major in [('ghcr.io/goauthentik/server:2025.8.6', 16),
                              ('ghcr.io/goauthentik/server:2026.8.8', 18),
                              (self.images['releases'][0], 19)]:
            with self.subTest(source=source, major=major), self.assertRaises(ValueError):
                upgrade.plan(self.images, source, major)

    def test_snapshot_compares_semantics_across_group_and_redirect_model_changes(self):
        parsed = ast.parse(upgrade.SNAPSHOT)
        group_model = object()
        namespace = {'Group': group_model}
        functions = ast.Module(body=[node for node in parsed.body if isinstance(node, ast.FunctionDef)
                                    and node.name in ('memberships', 'redirects')], type_ignores=[])
        exec(compile(functions, '<snapshot-compatibility>', 'exec'), namespace)
        actual = SimpleNamespace(model=group_model, values_list=lambda *args, **kwargs: ['stable-group'])
        unused = SimpleNamespace(model=object(), values_list=lambda *args, **kwargs: [])
        old_user = SimpleNamespace(groups=unused, ak_groups=actual)
        new_user = SimpleNamespace(groups=actual)
        self.assertEqual(namespace['memberships'](old_user), ['stable-group'])
        self.assertEqual(namespace['memberships'](old_user), namespace['memberships'](new_user))
        old = SimpleNamespace(redirect_uris=[SimpleNamespace(url='https://client.example.invalid/callback',
                                                          matching_mode='strict')])
        new = SimpleNamespace(redirect_uris=[SimpleNamespace(url='https://client.example.invalid/callback',
                                                          matching_mode='strict', redirect_uri_type='authorization')])
        self.assertEqual(namespace['redirects'](old), namespace['redirects'](new))
        new.redirect_uris[0].matching_mode = 'regex'
        self.assertNotEqual(namespace['redirects'](old), namespace['redirects'](new))
        new.redirect_uris[0].matching_mode = 'strict'
        new.redirect_uris[0].redirect_uri_type = 'logout'
        self.assertNotEqual(namespace['redirects'](old), namespace['redirects'](new))

    def test_defaults_match_the_reviewed_target_and_preserve_host_paths(self):
        defaults = yaml.safe_load((ROLE / 'defaults/main.yml').read_text())
        self.assertEqual(defaults['authentik_image'], self.images['releases'][-1])
        self.assertEqual(defaults['authentik_postgres_image'], self.images['postgres_image'])
        result = upgrade.candidate(self.source, self.images['releases'][-1], self.images['postgres_image'])
        self.assertEqual(result['name'], self.source['name'])
        self.assertEqual(set(result['networks']), {'backend'})
        self.assertEqual(result['services']['postgresql']['environment']['PGDATA'], '/var/lib/postgresql/data')
        for service in ('authentik-server', 'authentik-worker'):
            self.assertEqual(set(result['services'][service]['networks']), {'backend'})
            self.assertEqual(result['services'][service]['volumes'][0]['target'], '/data/media')
            self.assertEqual(result['services'][service]['volumes'][0]['source'], str(self.data / 'media'))
        self.assertEqual(self.source['services']['authentik-server']['volumes'][0]['target'], '/media')

    def test_ordinary_deployment_refuses_release_jump_without_changing_files(self):
        with patch.object(upgrade, 'model', return_value=self.source):
            with self.assertRaises(ValueError):
                upgrade.check_deployment(self.project, self.data,
                                         self.images['releases'][-1], self.images['postgres_image'])
        self.assertEqual((self.project / 'compose.yaml').read_bytes(), self.original)
        self.assertEqual((self.data / 'postgres/PG_VERSION').read_text(), '16\n')

    def test_preflight_refuses_anonymous_pgdata_before_stopping_writers(self):
        def command(argv, **kwargs):
            self.commands.append(argv)
            if 'ps' in argv:
                return b'container'
            if argv[:3] == ['docker', 'image', 'inspect']:
                if argv[-1] == 'sha256:' + 'b' * 64:
                    return json.dumps([{'RepoDigests': ['postgres@sha256:' + 'b' * 64]}]).encode()
                return json.dumps([{'Config': {'Labels': {
                    'org.opencontainers.image.version': 'refs/tags/version/2025.10.4'}},
                    'RepoDigests': ['ghcr.io/goauthentik/server@sha256:' + 'a' * 64]}]).encode()
            if argv[:2] == ['docker', 'inspect']:
                service = self.commands[-2][-1]
                info = {'Image': 'sha256:' + ('b' if service == 'postgresql' else 'a') * 64,
                        'Config': {'Image': self.source['services'][service]['image'],
                                   'Env': ['PGDATA=/var/lib/postgresql/19/docker']},
                        'State': {'Health': {'Status': 'healthy'}},
                        'Mounts': [{'Type': 'volume', 'Destination': '/var/lib/postgresql', 'Source': '/other'}]}
                return json.dumps([info]).encode()
            raise AssertionError(argv)
        with patch.object(upgrade, 'model', return_value=self.source), patch.object(upgrade, 'run', side_effect=command):
            with self.assertRaisesRegex(ValueError, 'PGDATA'):
                self.actor.preflight()
        self.assertFalse(any('stop' in command for command in self.commands))

    def fake_run(self, argv, **kwargs):
        self.commands.append(argv)
        if kwargs.get('output'):
            kwargs['output'].write(b'logical-backup')
        if 'shell' in argv:
            return ('UPGRADE_IDENTITY:' + json.dumps(self.subjects)).encode()
        return b''

    def fake_process(self, argv, **kwargs):
        self.commands.append(argv)
        if 'pg_restore' in argv:
            if self.fail_restore:
                raise subprocess.CalledProcessError(1, argv, stderr=b'synthetic restore failure')
            self.assertIn('--single-transaction', argv)
            self.assertIn('--exit-on-error', argv)
            (self.data / 'postgres/PG_VERSION').write_text('18\n')
        return SimpleNamespace(returncode=0)

    def apply(self, identity=None):
        with patch.object(self.actor, 'preflight', return_value=(self.source, 16, self.images['releases'])), \
                patch.object(upgrade, 'run', side_effect=self.fake_run), \
                patch.object(upgrade.subprocess, 'run', side_effect=self.fake_process), \
                patch.object(upgrade.os, 'chown'), \
                patch.object(upgrade, 'identity', return_value=identity or self.subjects):
            return self.actor.apply('fixture-01')

    def test_verified_upgrade_preserves_original_and_never_publishes_ingress(self):
        result = self.apply()
        self.assertEqual(result['phase'], 'verified-isolated')
        self.assertFalse(result['published'])
        self.assertEqual(result['completed'], self.images['releases'])
        work = self.data / 'upgrades/fixture-01'
        self.assertEqual((work / 'postgres-original/rows').read_bytes(), b'preserved-customer-rows')
        self.assertEqual((work / 'postgres-original/PG_VERSION').read_text(), '16\n')
        self.assertEqual((self.data / 'postgres/PG_VERSION').read_text(), '18\n')
        candidate = json.loads((self.project / 'compose.yaml').read_text())
        self.assertNotIn('ingress', candidate['services']['authentik-server']['networks'])
        self.assertEqual((work / 'state.json').stat().st_mode & 0o777, 0o600)
        with patch.object(upgrade, 'model', return_value=candidate), \
                patch.object(upgrade, 'run', side_effect=self.fake_run), patch.object(upgrade.os, 'chown'):
            self.actor.rollback(work)
            self.actor.rollback(work)
        self.assertEqual((self.data / 'postgres/rows').read_bytes(), b'preserved-customer-rows')
        self.assertEqual((self.project / 'compose.yaml').read_bytes(), self.original)
        for name in upgrade.PERSISTENT:
            self.assertEqual(list((self.data / name).iterdir()), [self.data / name / 'original'])

    def test_republished_candidate_cannot_silently_restore_pre_upgrade_state(self):
        self.apply()
        with patch.object(upgrade, 'model', return_value=self.source), patch.object(upgrade, 'run') as execute:
            with self.assertRaisesRegex(ValueError, 'republished'):
                self.actor.rollback(self.data / 'upgrades/fixture-01')
            execute.assert_not_called()

    def test_missing_rollback_image_lock_refuses_before_mutation(self):
        self.apply()
        work = self.data / 'upgrades/fixture-01'
        (work / 'rollback.compose.json').unlink()
        with patch.object(upgrade, 'run') as execute:
            with self.assertRaisesRegex(ValueError, 'rollback model'):
                self.actor.rollback(work)
            execute.assert_not_called()

    def test_restore_or_identity_failure_restores_the_cold_source(self):
        for failure in ('restore', 'identity'):
            with self.subTest(failure=failure):
                self.fail_restore = failure == 'restore'
                with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                    self.apply({'users': {'1': ['changed-subject', False]}})
                self.assertEqual((self.data / 'postgres/rows').read_bytes(), b'preserved-customer-rows')
                self.assertEqual((self.data / 'postgres/PG_VERSION').read_text(), '16\n')
                self.assertEqual((self.project / 'compose.yaml').read_bytes(), self.original)
                state = json.loads((self.data / 'upgrades/fixture-01/state.json').read_text())
                self.assertEqual(state['phase'], 'rolled-back')
                if failure == 'restore':
                    # Separate attempts remain identifiable, including their failure diagnostics.
                    (self.data / 'upgrades/fixture-01').rename(self.data / 'upgrades/restore-attempt')

    def test_failed_preflight_and_low_disk_never_stop_or_modify_the_source(self):
        with patch.object(self.actor, 'preflight', side_effect=ValueError('unhealthy source')), \
                patch.object(upgrade, 'run') as execute:
            with self.assertRaises(ValueError):
                self.actor.apply('fixture-01')
            execute.assert_not_called()
        with patch.object(self.actor, 'preflight', return_value=(self.source, 16, self.images['releases'])), \
                patch.object(upgrade.shutil, 'disk_usage', return_value=SimpleNamespace(free=1)), \
                patch.object(upgrade, 'run') as execute:
            with self.assertRaisesRegex(ValueError, 'disk space'):
                self.actor.apply('fixture-01')
            execute.assert_not_called()
        self.assertFalse((self.data / 'upgrades').exists())
        self.assertEqual((self.project / 'compose.yaml').read_bytes(), self.original)

    def test_existing_identity_changes_fail_but_new_system_objects_are_allowed(self):
        value = copy.deepcopy(self.subjects)
        value['users']['new-system-account'] = ['new', True]
        upgrade.preserved(self.subjects, value)
        value['keys']['key'] = ['different-certificate']
        with self.assertRaises(ValueError):
            upgrade.preserved(self.subjects, value)

    def test_linked_presentation_files_cannot_escape_the_data_root(self):
        outside = self.root / 'outside'
        outside.mkdir()
        protected = outside / 'protected'
        protected.write_bytes(b'keep unchanged')
        folder = self.data / 'media/branding'
        folder.mkdir()
        linked = folder / 'login-v2.js'
        linked.symlink_to(protected)
        with self.assertRaisesRegex(ValueError, 'linked'):
            self.actor.install_assets()
        self.assertEqual(protected.read_bytes(), b'keep unchanged')
        self.assertFalse((self.data / 'templates/if').exists())
        linked.unlink()
        (self.data / 'templates/branding').symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'linked'):
            self.actor.install_assets()
        self.assertEqual(protected.read_bytes(), b'keep unchanged')

    def test_entry_point_retains_environment_guards_and_stages_assets(self):
        play = yaml.safe_load((ROOT / 'ansible/playbooks/authentik-upgrade.yml').read_text())[0]
        self.assertEqual(play['pre_tasks'][0]['ansible.builtin.import_tasks'], 'tasks/validate-target.yml')
        self.assertEqual(play['tasks'][0]['ansible.builtin.import_role']['tasks_from'], 'upgrade')
        tasks = yaml.safe_load((ROLE / 'tasks/upgrade.yml').read_text())
        self.assertTrue(tasks[-1]['no_log'])
        self.assertIn('/upgrade-assets/', yaml.safe_dump(tasks))
