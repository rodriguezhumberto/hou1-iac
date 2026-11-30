"""Exercise scan scope, report-only findings, failed scans and manifest coverage."""

import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('security_scan', ROOT / 'scripts/security_scan.py')
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)


class SecurityScanTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = self.root / 'reports'
        self.manifest = self.root / 'requirements.txt'
        self.manifest.write_text('example==1.0\n')
        (self.root / '.env').write_text('PRIVATE_INPUT=must-not-be-copied\n')
        self.calls = []

    def execute(self, argv, **kwargs):
        self.calls.append(argv)
        if '--version' in argv:
            return subprocess.CompletedProcess(argv, 0, stdout='Version: fixture\n')
        if 'fs' in argv:
            stage = Path(argv[-1])
            self.assertEqual([path.name for path in stage.iterdir()], ['requirements.txt'])
            self.assertFalse((stage / '.env').exists())
        report = Path(argv[argv.index('--output') + 1])
        report.write_text(json.dumps({'SchemaVersion': 2, 'Results': [
            {'Target': 'requirements.txt', 'Packages': [{'Name': 'example'}],
             'Vulnerabilities': [{'Severity': 'HIGH', 'VulnerabilityID': 'fixture'}]}]}))
        return subprocess.CompletedProcess(argv, 0)

    def test_findings_are_reported_and_only_declared_manifests_are_staged(self):
        with patch.object(scanner, 'declarations', return_value=([self.manifest], ['example/component:1'])):
            index = scanner.scan(self.root, self.output, execute=self.execute)
        self.assertEqual(index['status'], 'complete')
        self.assertEqual(len(index['reports']), 2)
        self.assertEqual(index['reports'][0]['findings'], {'HIGH': 1})
        self.assertTrue((self.output / 'summary.md').exists())

    def test_exact_local_image_id_skips_repository_and_remote_discovery(self):
        image = 'sha256:' + 'a' * 64
        with patch.object(scanner, 'declarations', side_effect=AssertionError('must not discover')):
            index = scanner.scan(self.root, self.output, [image, image], 'docker', self.execute)
        self.assertEqual(len(index['reports']), 1)
        self.assertEqual(index['reports'][0]['target'], image)
        self.assertIn('docker', self.calls[-1])
        self.assertEqual(index['scope'], 'explicit-images')

    def test_scanner_error_is_fatal_and_preserves_the_failed_attempt(self):
        def fail(argv, **kwargs):
            if '--version' in argv:
                return self.execute(argv, **kwargs)
            raise subprocess.CalledProcessError(1, argv)
        with self.assertRaises(subprocess.CalledProcessError):
            scanner.scan(self.root, self.output, ['example/component:1'], execute=fail)
        saved = json.loads((self.output / 'scan-index.json').read_text())
        self.assertEqual(saved['status'], 'failed')
        self.assertEqual(saved['reports'][0]['status'], 'failed')
        self.assertIn('failed', (self.output / 'summary.md').read_text())
        with self.assertRaises(ValueError):
            scanner.scan(self.root, self.output, ['example/component:1'], execute=self.execute)

    def test_empty_or_incomplete_manifest_analysis_cannot_pass_as_no_findings(self):
        for number, results in enumerate([[], [{'Target': 'requirements.txt', 'Packages': []}]]):
            with self.subTest(results=results):
                def incomplete(argv, results=results, **kwargs):
                    result = self.execute(argv, **kwargs)
                    if '--output' in argv:
                        Path(argv[argv.index('--output') + 1]).write_text(json.dumps(
                            {'SchemaVersion': 2, 'Results': results}))
                    return result
                output = self.root / f'incomplete-{number}'
                with (patch.object(scanner, 'declarations', return_value=([self.manifest], ['example/component:1'])),
                      self.assertRaisesRegex(ValueError, 'did not analyze')):
                    scanner.scan(self.root, output, execute=incomplete)
                self.assertEqual(json.loads((output / 'scan-index.json').read_text())['status'], 'failed')

    def test_invalid_scanner_report_is_not_accepted(self):
        path = self.root / 'invalid.json'
        for report in [{}, {'SchemaVersion': 2}, {'SchemaVersion': 1, 'Results': []}]:
            path.write_text(json.dumps(report))
            with self.assertRaises(ValueError):
                scanner.report_counts(path)

    def test_deployed_image_requires_a_digest_from_this_repository(self):
        image = 'ghcr.io/example/application/app@sha256:' + 'a' * 64
        environment = {'GITHUB_REPOSITORY': 'example/application', 'DEPLOYED_APPLICATION_IMAGE': image}
        self.assertEqual(scanner.deployed_image(environment), image)
        for selected in [image.replace('example/application', 'other/application'),
                         'ghcr.io/example/application/app:latest', image[:-1], '']:
            with self.assertRaises(ValueError):
                scanner.deployed_image({**environment, 'DEPLOYED_APPLICATION_IMAGE': selected})
