"""CI pin validation and checksum enforcement without downloads or installation."""

import copy
import importlib.util
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tarfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('ci_dependencies', ROOT / 'scripts/ci_dependencies.py')
ci = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ci)


class CiDependenciesTest(unittest.TestCase):
    def test_invalid_versions_checksums_and_environment_injection_fail(self):
        original = ci.load()
        for section, name, field, value in [
                ('downloads', 'age', 'version', 'v1.2.1\nINJECT=1'),
                ('downloads', 'sops', 'sha256', 'bad'),
                ('downloads', 'sops', 'repository', 'other/repository')]:
            with self.subTest(field=field):
                values = copy.deepcopy(original)
                values[section][name][field] = value
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / '.github').mkdir()
                    (root / '.github/ci-dependencies.json').write_text(json.dumps(values))
                    with self.assertRaises(ValueError):
                        ci.load(root)

    def test_release_checksums_guard_both_installations(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/validate.yml').read_text())
        step = next(step for step in workflow['jobs']['validate']['steps']
                    if step.get('name') == 'Install SOPS/age test tools')
        for damaged in [None, 'age', 'sops']:
            with self.subTest(damaged=damaged), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                archive = io.BytesIO()
                with tarfile.open(fileobj=archive, mode='w:gz') as tar:
                    for name in ['age/age', 'age/age-keygen']:
                        item = tarfile.TarInfo(name)
                        item.size = 7
                        tar.addfile(item, io.BytesIO(b'fixture'))
                payloads = {'age': archive.getvalue(), 'sops': b'fixture sops'}
                environment = ci.environment(ci.load())
                for name, payload in payloads.items():
                    environment[name.upper() + '_SHA256'] = hashlib.sha256(payload).hexdigest()
                    (root / (name + '-payload')).write_bytes(
                        b'counterfeit' if damaged == name else payload)
                gh = root / 'gh'
                gh.write_text('''#!/bin/sh
case "$*" in
  *FiloSottile/age*) source="$RUNNER_TEMP/age-payload" ;;
  *getsops/sops*) source="$RUNNER_TEMP/sops-payload" ;;
  *) exit 1 ;;
esac
while [ "$1" != "--output" ]; do shift; done
cp "$source" "$2"
''')
                gh.chmod(0o755)
                sudo = root / 'sudo'
                sudo.write_text('#!/bin/sh\necho installed >> "$RUNNER_TEMP/installed"\n')
                sudo.chmod(0o755)
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', step['run']],
                                        env={**os.environ, **environment,
                                             'PATH': str(root) + os.pathsep + os.environ['PATH'],
                                             'RUNNER_TEMP': str(root)},
                                        capture_output=True, text=True, timeout=10)
                installed = (root / 'installed').read_text().count('installed') if (root / 'installed').exists() else 0
                self.assertEqual(installed, {None: 2, 'age': 0, 'sops': 1}[damaged],
                                 result.stdout + result.stderr)
                self.assertEqual(result.returncode == 0, damaged is None, result.stdout + result.stderr)
