"""Exercise current production input selection and runtime rendering with disposable keys."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

from helpers import ROOT, ROLES, fixture_inventory, guard_play, run_play, run_plays

ENTRYPOINT = ROOT / 'scripts/deploy-production.py'
PLAYBOOK = ROOT / 'ansible/playbooks/hou1.yml'
MODE_GUARD = 'Require invocation-scoped inputs for established production webstack deployments'
LEGACY_FLAG = 'webstack_preserve_runtime_environment'


class ProductionDeploymentGuardTest(unittest.TestCase):
    def test_established_production_guard_covers_webstack_tags_and_preserves_bootstrap(self):
        play = yaml.safe_load(PLAYBOOK.read_text())[0]
        guard = next(task for task in play['pre_tasks'] if task['name'] == MODE_GUARD)
        self.assertEqual(set(guard['tags']), set(next(
            role['tags'] for role in play['roles'] if role['role'] == 'webstack')))
        self.assertLess(play['pre_tasks'].index(guard), next(
            index for index, task in enumerate(play['pre_tasks']) if 'ansible.builtin.setup' in task))

        scenarios = [
            ('prod_hou1', {LEGACY_FLAG: True}, MODE_GUARD),
            ('prod_hou1', {'hou1_production_deployment_mode': 'reconcile', LEGACY_FLAG: True}, MODE_GUARD),
            ('prod_hou1', {'hou1_production_deployment_mode': 'image-only', LEGACY_FLAG: False}, MODE_GUARD),
            ('prod_hou1', {'hou1_production_deployment_mode': 'reconcile', LEGACY_FLAG: False}, None),
            ('prod_hou1', {'hou1_production_deployment_mode': 'image-only', LEGACY_FLAG: True}, None),
            ('prod_hou1_init', {'node_bootstrap': True}, None),
            ('test_hou1', {}, None),
        ]
        plays = [dict(guard_play(values, [guard], expected), hosts=host)
                 for host, values, expected in scenarios]
        result = run_plays(plays, inventory_source=fixture_inventory())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(shutil.which('sops') and shutil.which('age-keygen'), 'SOPS and age required')
class ProductionDeploymentTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = self.root / 'fixture.agekey'
        self.pointer = self.root / 'production-application-inputs-active'
        self.inventory = self.root / 'fixture inventory.yml'
        self.inventory.write_text(yaml.safe_dump(fixture_inventory()))
        subprocess.run(['age-keygen', '-o', str(self.key)], check=True, capture_output=True)
        self.recipient = subprocess.check_output(['age-keygen', '-y', str(self.key)], text=True).strip()
        self.entrypoint = run_path(str(ENTRYPOINT))['main']
        self.processes = []
        self.fixture_secret = 'fixture-secret-for-production-deployment-test'
        self.values = dict(
            cms_environment='production', deploy_environment='prod', care_enabled=True,
            care_public_availability=True, application_image_revision='a' * 40, deploy_ref='a' * 40,
            application_image_reference='ghcr.io/fixture/application@sha256:' + 'b' * 64,
            app_directory=str(self.root), primary_domain='site.example.invalid',
            public_site_origin='https://site.example.invalid', staff_domain='staff.example.invalid',
            webstack_secondary_site_enabled=False, staff_cert_dir='staff-fixture',
            ssl_domains=[], netbird_ip='100.90.0.1', netbird_subnet='100.90.0.0/16',
            staff_vpn_subnet='100.90.0.0/16', hou1_backup_enabled=True,
            staff_oidc_issuer='https://identity.example.invalid/application/o/staff/',
            staff_oidc_client_id='fixture', staff_oidc_client_secret=self.fixture_secret,
            public_hcaptcha_site_key='fixture', hcaptcha_secret_key=self.fixture_secret,
            VAPID_PUBLIC_KEY='fixture', VAPID_PRIVATE_KEY=self.fixture_secret,
            VAPID_SUBJECT='mailto:test@example.invalid', STAFF_PASSWORD=self.fixture_secret,
            STAFF_SESSION_SECRET=self.fixture_secret, webstack_preserve_runtime_environment=True,
        )

    def private_file(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        path.chmod(0o600)
        return path

    def encrypt(self, name, values):
        result = subprocess.run(
            ['sops', '--encrypt', '--config', '/dev/null', '--age', self.recipient,
             '--input-type', 'json', '--output-type', 'json', '/dev/stdin'],
            input=json.dumps(values).encode(), check=True, capture_output=True, cwd=self.root,
        )
        return self.private_file(name, result.stdout)

    def select(self, bundle):
        self.private_file(self.pointer.name, f'{bundle}\n'.encode())

    def invoke(self, *args, run_ansible=None):
        real_run = subprocess.run

        def run(command, **kwargs):
            if command[0] != 'ansible-playbook' or str(PLAYBOOK) not in command:
                return real_run(command, **kwargs)
            extra_vars = Path(command[command.index('-e') + 1][1:])
            self.assertEqual(extra_vars.stat().st_mode & 0o777, 0o600)
            self.assertEqual(extra_vars.parent.stat().st_mode & 0o777, 0o700)
            self.processes.append((command, json.loads(extra_vars.read_bytes()), extra_vars))
            self.assertEqual(kwargs['env']['ANSIBLE_HOST_PATTERN_MISMATCH'], 'error')
            self.assertEqual(kwargs['env']['ANSIBLE_HOST_KEY_CHECKING'], 'True')
            return subprocess.CompletedProcess(command, run_ansible(extra_vars) if run_ansible else 17)

        env = {name: value for name, value in os.environ.items() if not name.startswith('SOPS_')}
        env.update(XDG_STATE_HOME=str(self.root), XDG_CONFIG_HOME=str(self.root),
                   SOPS_AGE_KEY_FILE=str(self.key))
        output = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(subprocess, 'run', side_effect=run), \
                patch.object(sys, 'argv', [str(ENTRYPOINT), *args]), redirect_stdout(output), redirect_stderr(output):
            try:
                status = self.entrypoint()
            except SystemExit as exc:
                status = exc.code
        self.assertNotIn(str(self.root), output.getvalue())
        self.assertNotIn(self.fixture_secret, output.getvalue())
        self.assertTrue(all(not path.exists() for _, _, path in self.processes))
        return status, output.getvalue()

    def test_current_configuration_renders_and_image_only_preserves_installed_files(self):
        care_key = 'ab' * 32
        care = self.encrypt('care.enc.json', dict(CARE_ENVIRONMENT='production', CARE_DATA_KEYS={'v1': care_key}))
        self.values.update(care_secret_source=str(care), care_controller_age_key_file=str(self.key))
        frozen = self.encrypt('old inputs.enc.json', {**self.values, 'care_public_availability': False})
        current = self.encrypt('current inputs.enc.json', self.values)
        self.select(current)
        target = self.root / '.care.env'
        target.write_text('CARE_PUBLIC_AVAILABILITY=false\n')

        tasks = [{'ansible.builtin.include_role': {'name': 'webstack', 'tasks_from': 'care'}}]
        runtime = yaml.safe_load((ROLES / 'webstack/tasks/runtime.yml').read_text())
        for task in runtime:
            template = task.get('ansible.builtin.template')
            if template:
                self.assertEqual([template.pop('owner'), template.pop('group'), template['mode']],
                                 ['root', 'root', '0600'])
                template['src'] = str(ROLES / 'webstack/templates' / template['src'])
            tasks.append(task)

        def render(extra_vars):
            result = run_play({}, tasks, extra_args=['-e', f'@{extra_vars}'])
            self.assertNotIn(care_key, result.stdout + result.stderr)
            self.assertNotIn(self.fixture_secret, result.stdout + result.stderr)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.returncode

        deployment = ('--inventory', str(self.inventory), '--scope', 'webstack', '--mode')
        self.assertEqual(self.invoke(*deployment, 'reconcile', run_ansible=render)[0], 0)
        command, inputs, _ = self.processes[-1]
        self.assertEqual(command[1:6], ['-i', str(self.inventory), str(PLAYBOOK), '--limit', 'prod_hou1'])
        self.assertEqual(command[-2:], ['--tags', 'webstack'])
        self.assertEqual(inputs['target_hosts'], 'prod_hou1')
        self.assertIs(inputs[LEGACY_FLAG], False)
        self.assertIn('CARE_PUBLIC_AVAILABILITY=true\n', target.read_text())
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(care_key, (self.root / '.env').read_text())
        retained = [(path.read_bytes(), path.stat().st_mtime_ns) for path in (target, self.root / '.env')]

        self.select(frozen)
        self.assertEqual(self.invoke(*deployment, 'image-only', run_ansible=render)[0], 0)
        self.assertIs(self.processes[-1][1][LEGACY_FLAG], True)
        self.assertEqual(retained, [(path.read_bytes(), path.stat().st_mtime_ns)
                                    for path in (target, self.root / '.env')])

        disabled = self.encrypt('next.enc.json', {**self.values, 'care_enabled': False,
                                                  'care_public_availability': False})
        self.select(disabled)
        self.assertEqual(self.invoke(*deployment, 'reconcile', run_ansible=render)[0], 0)
        self.assertFalse(target.exists())
        self.assertEqual(self.invoke(*deployment, 'reconcile', '--rollback-inputs', str(frozen),
                                     run_ansible=render)[0], 0)
        self.assertIn('CARE_PUBLIC_AVAILABILITY=false\n', target.read_text())
        self.assertEqual(self.pointer.read_text(), f'{disabled}\n')

    def test_invalid_inputs_never_start_ansible(self):
        valid = self.encrypt('valid.enc.json', self.values)
        damaged = self.private_file('damaged.enc.json', b'{"fixture": "plaintext"}')
        broad_access = self.encrypt('broad.enc.json', self.values)
        broad_access.chmod(0o644)
        scenarios = [
            (None, 'pointer is missing'),
            ('relative.enc.json', 'one absolute bundle path'),
            (f'{valid}\n{valid}', 'one absolute bundle path'),
            (self.root / 'missing.enc.json', 'bundle is missing'),
            (broad_access, 'operator-owned private regular file'),
            (damaged, 'decrypt and authenticate'),
        ]
        for name, changes, error in [
            ('environment', {'deploy_environment': 'test'}, 'established production'),
            ('bootstrap', {'node_bootstrap': True}, 'established production'),
            ('target', {'target_hosts': 'hou1_test'}, 'deployment controls'),
            ('mode', {'hou1_production_deployment_mode': 'image-only'}, 'deployment controls'),
            ('boolean', {'care_public_availability': 'true'}, 'consistent boolean'),
            ('missing-setting', {'care_public_availability': None}, 'consistent boolean'),
            ('revision', {'deploy_ref': 'main'}, 'matching source revisions'),
        ]:
            scenarios.append((self.encrypt(f'{name}.enc.json', {**self.values, **changes}), error))
        for selection, error in scenarios:
            with self.subTest(error=error):
                if selection is not None:
                    self.select(selection)
                status, output = self.invoke('--inventory', str(self.inventory), '--mode', 'reconcile')
                self.assertEqual(status, 1, output)
                self.assertIn(error, output)
        self.assertEqual(self.processes, [])

    def test_local_check_and_ansible_error_keep_inputs_private(self):
        self.select(self.encrypt('current.enc.json', self.values))
        status, output = self.invoke('--mode', 'reconcile', '--check-inputs')
        self.assertEqual(status, 0, output)
        self.assertIn('Validated current production inputs for reconcile. Bundle SHA-256', output)
        self.assertEqual(self.processes, [])
        status, output = self.invoke('--inventory', str(self.inventory), '--mode', 'reconcile')
        self.assertEqual(status, 17, output)
        self.assertEqual(self.processes[-1][0][-2:], ['--tags', 'deploy'])
        status, output = self.invoke('--inventory', str(self.inventory), '--mode', 'reconcile', '--scope', 'host')
        self.assertEqual(status, 17, output)
        self.assertNotIn('--tags', self.processes[-1][0])

    def test_reconcile_preflight_rejects_incomplete_runtime_but_retained_image_only_still_works(self):
        values = {**self.values, 'VAPID_PRIVATE_KEY': {'bad': self.fixture_secret}}
        del values['public_hcaptcha_site_key'], values['staff_oidc_client_secret']
        older = self.encrypt('retained.enc.json', values)
        self.select(older)
        for args in [('--check-inputs',), ('--inventory', str(self.inventory))]:
            with self.subTest(args=args):
                status, output = self.invoke('--mode', 'reconcile', *args)
                self.assertEqual(status, 1, output)
                self.assertIn('runtime settings for reconcile', output)
                for field in ('public_hcaptcha_site_key', 'VAPID_PRIVATE_KEY', 'staff_oidc_client_secret'):
                    self.assertIn(field, output)
        self.assertEqual(self.processes, [])

        args = ('--mode', 'image-only', '--rollback-inputs', str(older))
        self.assertEqual(self.invoke(*args, '--check-inputs')[0], 0)
        self.assertEqual(self.invoke(*args, '--inventory', str(self.inventory))[0], 17)
        self.assertIs(self.processes[-1][1][LEGACY_FLAG], True)

    def test_reconcile_without_care_or_oidc_accepts_existing_non_oidc_configuration(self):
        values = {**self.values, 'care_enabled': False, 'care_public_availability': False}
        del values['staff_oidc_issuer'], values['staff_oidc_client_id'], values['staff_oidc_client_secret']
        self.select(self.encrypt('non-oidc.enc.json', values))
        self.assertEqual(self.invoke('--mode', 'reconcile', '--check-inputs')[0], 0)

    def test_current_and_rollback_bundles_cannot_skip_identity_admission_locking(self):
        flag = 'identity_admission_capture_admitted'
        stale = self.encrypt('stale.enc.json', {**self.values, flag: True})
        self.select(stale)
        for mode, extra_args in [('reconcile', ()),
                                 ('image-only', ('--rollback-inputs', str(stale), '--scope', 'host'))]:
            with self.subTest(mode=mode):
                status, output = self.invoke('--inventory', str(self.inventory), '--mode', mode, *extra_args)
                self.assertEqual(status, 17, output)
                self.assertIs(self.processes[-1][1][flag], False)
