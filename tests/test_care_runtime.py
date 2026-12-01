"""Check environment binding and private application configuration rendering."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from helpers import ROLES, run_play

WEBSTACK = ROLES / 'webstack'


@unittest.skipUnless(shutil.which('sops') and shutil.which('age-keygen'), 'SOPS and age required')
class CareRuntimeTest(unittest.TestCase):
    def test_key_bundle_is_environment_bound_and_renders_only_to_the_care_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            identity = root / 'fixture.agekey'
            subprocess.run(['age-keygen', '-o', str(identity)], check=True, capture_output=True)
            recipient = subprocess.check_output(['age-keygen', '-y', str(identity)], text=True).strip()
            key = 'ab' * 32
            bundle = root / 'care.enc.json'
            with bundle.open('wb') as output:
                subprocess.run(['sops', '--encrypt', '--age', recipient, '--input-type', 'json',
                                '--output-type', 'json', '/dev/stdin'], cwd=root, check=True,
                               input=json.dumps({'CARE_ENVIRONMENT': 'test',
                                                 'CARE_DATA_KEYS': {'v1': key}}).encode(), stdout=output)
            target = root / '.care.env'
            tasks = [
                {'ansible.builtin.include_role': {'name': 'webstack', 'tasks_from': 'care'}},
                {'ansible.builtin.template': {'src': str(WEBSTACK / 'templates/care.env.j2'),
                                              'dest': str(target), 'mode': '0600'}, 'no_log': True},
            ]
            variables = {
                'care_enabled': True, 'care_public_availability': True, 'hou1_backup_enabled': True,
                'staff_oidc_issuer': 'https://identity.example.invalid/application/o/staff/',
                'staff_domain': 'staff.example.invalid', 'care_data_key_id': 'v1',
                'care_secret_source': str(bundle), 'care_controller_age_key_file': str(identity),
            }
            accepted = run_play({**variables, 'cms_environment': 'test'}, tasks)
            self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
            self.assertNotIn(key, accepted.stdout + accepted.stderr)
            self.assertEqual(os.stat(target).st_mode & 0o777, 0o600)
            self.assertIn("CARE_DATA_KEYS='", target.read_text())
            self.assertIn('CARE_PUBLIC_AVAILABILITY=true', target.read_text())
            target.unlink()

            # The metadata-only deployment path validates the retained files
            # but must not reopen encrypted inputs or rewrite the care key.
            preflight_tasks = tasks[:1] + [{'ansible.builtin.assert': {'that': 'care_decrypted is not defined'}}]
            preserved = run_play({
                **variables, 'cms_environment': 'test', 'webstack_preserve_runtime_environment': True,
                'care_secret_source': str(root / 'missing-care.enc.json'),
            }, preflight_tasks)
            self.assertEqual(preserved.returncode, 0, preserved.stdout + preserved.stderr)
            self.assertFalse(target.exists())


            for changes in ({'cms_environment': 'production'},
                            {'cms_environment': 'test', 'care_data_key_id': 'missing'}):
                rejected = run_play({**variables, **changes}, tasks)
                self.assertNotEqual(rejected.returncode, 0)
                self.assertNotIn(key, rejected.stdout + rejected.stderr)
                self.assertFalse(target.exists())
