"""A valid config must also discover the expected versions and image digests."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('renovate_extraction', ROOT / 'scripts/check_renovate_extraction.py')
coverage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(coverage)


class RenovateExtractionTest(unittest.TestCase):
    def test_composite_action_dependencies_are_required(self):
        source = '.github/actions/validation-tools/action.yml'
        required = coverage.expected()
        composite = {record for record in required if record[0] == source}
        self.assertEqual({record[2] for record in composite}, {'actions/setup-python', 'actions/cache'})
        with self.assertRaises(ValueError):
            coverage.check(required, required - composite)

    def test_missing_dependency_wrong_version_and_lost_digest_fail(self):
        required = {coverage.key('vars.yml', 'docker', 'example/component', '1', 'sha256:' + 'a' * 64)}
        for actual in [set(), {coverage.key('vars.yml', 'docker', 'example/component', '2', 'sha256:' + 'a' * 64)},
                       {coverage.key('vars.yml', 'docker', 'example/component', '1')}]:
            with self.assertRaises(ValueError):
                coverage.check(required, actual)
        coverage.check(required, required)

    def test_native_log_is_parsed_and_execution_errors_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'extract.jsonl'
            event = {'msg': 'Extracted dependencies', 'packageFiles': {'pip_requirements': [
                {'packageFile': 'requirements.txt', 'deps': [
                    {'depName': 'Example_Package', 'datasource': 'pypi', 'currentValue': '==1.0'}]}]}}
            path.write_text('progress\n' + json.dumps(event) + '\n')
            self.assertEqual(coverage.extracted(path), {coverage.key('requirements.txt', 'pypi', 'example-package', '1.0')})
            path.write_text(json.dumps({'level': 50, 'msg': 'tool failed'}) + '\n' + json.dumps(event))
            with self.assertRaises(ValueError):
                coverage.extracted(path)

