"""Shards preserve discovery coverage, fixture ordering and failure status."""

import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('test_shards', ROOT / 'scripts/test_shards.py')
shards = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(shards)


def case(module, method='runTest', fails=False):
    def run(self):
        if fails:
            self.fail('fixture failure')
    cls = type('Fixture', (unittest.TestCase,), {'__module__': module, method: run})
    return cls(method)


class TestShardsTest(unittest.TestCase):
    def test_balance_is_deterministic_and_includes_unmeasured_modules_once(self):
        modules = ['heavy', 'medium', 'light', 'new']
        weights = {'heavy': 20, 'medium': 10, 'light': 5, 'removed': 100}
        expected = [['heavy'], ['light', 'medium', 'new']]
        self.assertEqual(shards.partition(modules, weights, 2), expected)
        self.assertEqual(shards.partition(reversed(modules), weights, 2), expected)
        self.assertEqual(sorted(module for bucket in expected for module in bucket), sorted(modules))

    def test_invalid_costs_and_shard_counts_are_rejected(self):
        for value in [0, -1, float('inf'), float('nan'), '1', True]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                shards.partition(['module'], {'module': value}, 1)
        for count in [0, -1]:
            with self.assertRaises(ValueError):
                shards.partition(['module'], {}, count)
        for argv in [[], ['--shard', '0'], ['--shard', '5'], ['--shard', '1', '--shards', '0']]:
            with self.subTest(argv=argv), patch('sys.stderr', new_callable=io.StringIO), \
                    self.assertRaises(SystemExit) as error:
                shards.main(argv)
            self.assertEqual(error.exception.code, 2)

    def test_nested_discovery_keeps_module_and_class_fixture_order(self):
        tests = [case('alpha', 'test_one'), case('alpha', 'test_two'), case('beta')]
        groups = shards.group_tests(unittest.TestSuite([
            unittest.TestSuite([unittest.TestSuite(tests[:2])]), tests[2]]))
        self.assertEqual(list(groups), ['alpha', 'beta'])
        self.assertEqual(groups['alpha'], tests[:2])
        self.assertEqual(groups['beta'], tests[2:])

    def test_real_suite_is_covered_exactly_once_and_modules_are_not_split(self):
        loader = unittest.TestLoader()
        suite = loader.discover(str(ROOT / 'tests'))
        self.assertFalse(loader.errors, loader.errors)
        groups = shards.group_tests(suite)
        weights = json.loads((ROOT / '.github/test-durations.json').read_text())['module_seconds']
        partitions = shards.partition(groups, weights, 4)
        self.assertTrue(all(partitions))
        assigned = [name for bucket in partitions for name in bucket]
        self.assertEqual(sorted(assigned), sorted(groups))
        self.assertEqual(len(assigned), len(set(assigned)))
        self.assertEqual(sum(len(groups[name]) for name in assigned), suite.countTestCases())

    def test_public_wrapper_lists_the_shard_with_repository_package_imports(self):
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/validate.py'),
                                 'test-shard', '--shard', '1', '--shards', '4', '--list'],
                                cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        modules = json.loads(result.stdout.splitlines()[-1])
        self.assertTrue(modules)
        self.assertEqual(len(modules), len(set(modules)))

    def run_fixture(self, tests, argv, errors=()):
        loader = unittest.TestLoader()
        loader.errors.extend(errors)
        with patch.object(shards.unittest, 'TestLoader', return_value=loader), \
                patch.object(loader, 'discover', return_value=unittest.TestSuite(tests)), \
                patch('sys.stderr', new_callable=io.StringIO), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            code = shards.main(argv)
        return code, output.getvalue()

    def test_runner_propagates_failures_and_lists_without_executing(self):
        code, output = self.run_fixture([case('alpha')], ['--shard', '1', '--shards', '1'])
        self.assertEqual(code, 0)
        self.assertIn('Module timings', output)
        code, _ = self.run_fixture([case('alpha', fails=True)], ['--shard', '1', '--shards', '1'])
        self.assertEqual(code, 1)
        code, output = self.run_fixture([case('alpha', fails=True)],
                                        ['--shard', '1', '--shards', '1', '--list'])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output), ['alpha'])

    def test_discovery_errors_and_empty_shards_fail_closed(self):
        with self.assertRaises(SystemExit) as error:
            self.run_fixture([case('alpha')], ['--shard', '1'], errors=['fixture import failure'])
        self.assertEqual(error.exception.code, 1)
        for tests, index in [([], 1), ([case('alpha')], 2)]:
            with self.subTest(index=index), self.assertRaises(SystemExit) as error:
                self.run_fixture(tests, ['--shard', str(index)])
            self.assertEqual(error.exception.code, 2)


class WorkflowGateTest(unittest.TestCase):
    def test_gate_requires_every_lane_even_on_failure_skip_or_cancellation(self):
        import os
        workflow = yaml.safe_load((ROOT / '.github/workflows/validate.yml').read_text())
        gate = workflow['jobs']['validate']
        self.assertEqual(gate['if'], 'always()')
        self.assertEqual(set(gate['needs']), {'static', 'tests'})
        step = gate['steps'][0]
        for static in ['success', 'failure', 'skipped', 'cancelled']:
            for tests in ['success', 'failure', 'skipped', 'cancelled']:
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', step['run']],
                                        env={**os.environ, 'STATIC_RESULT': static, 'TEST_RESULT': tests},
                                        capture_output=True, timeout=5)
                self.assertEqual(result.returncode == 0, static == tests == 'success', (static, tests))
