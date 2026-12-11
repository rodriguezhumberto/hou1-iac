"""Pin a production-shaped point with disposable ciphertext and source history."""

from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests import test_backup_protocol as backup
from tests import test_host_recovery as recovery

SCRIPT = backup.ROOT / 'scripts/production-rollback-point.py'
INFRA_REVISION = '1' * 40
CREATED = int(datetime(2026, 1, 1, 1, tzinfo=timezone.utc).timestamp())


@unittest.skipUnless(shutil.which('age') and shutil.which('age-keygen'), 'age and age-keygen required')
class ProductionRollbackPointTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = self.root / 'rollback'
        self.scratch = self.root / 'scratch'
        self.copied = self.root / 'copied'
        for directory in (self.store, self.scratch, self.copied):
            directory.mkdir(mode=0o700)
        self.repo = self.root / 'source'
        self.repo.mkdir()
        self.git('init', '-b', 'recovery')
        (self.repo / 'astro-app').mkdir()
        (self.repo / 'astro-app/Dockerfile').write_text('FROM scratch\n')
        self.git('add', '.')
        self.git('commit', '-m', 'Fixture release')
        self.revision = self.git('rev-parse', 'HEAD')
        self.bundle = self.root / 'staff.bundle'
        self.git('bundle', 'create', str(self.bundle), 'refs/heads/recovery')
        self.config, self.identity = backup.BackupProtocolTest().fixture(self.root)
        self.config['environment'] = 'production'
        self.image = recovery.prepare.artifact.REPOSITORY + '@sha256:' + 'a' * 64
        self.receipt = dict(schema=1, image=self.image, revision=self.revision, platform='linux/amd64',
                            image_id='sha256:' + 'b' * 64)
        app = Path(self.config['app']['root'])
        (app / 'application-image.json').write_text(json.dumps(self.receipt))
        (app / 'docker-compose.yml').write_text(json.dumps({'services': {'astro-app': {'image': self.image}}}))
        (app / 'docker-compose.override.yml').write_text('{}')
        self.images = recovery.lock()
        self.images.pop('node')
        self.images['astro-app'] = self.image
        self.auth_compose = Path(self.config['authentik']['root']) / 'compose.yaml'
        postgres = self.images['postgresql'].replace('postgres@', 'postgres:18.7-alpine@')
        self.auth_compose.write_text(json.dumps({'services': {'postgresql': {'image': postgres}}}))
        self.lock = self.root / 'image-lock.json'
        self.lock.write_text(json.dumps(self.images))
        self.source = self.capture(CREATED)

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Fixture',
                               '-c', 'user.email=fixture@example.invalid', *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def capture(self, created):
        source = backup.source
        snapshot = source.snapshot

        def command(argv, *, step, output=None, timeout=300):
            if '--format' in argv:
                return backup.writer_status()
            if 'ps' in argv:
                return b'authentik-server\nauthentik-worker\nastro-app\nnetbird-server\n'
            if 'pg_dump' in argv:
                output.write(b'CREATE TABLE recovered (value text);\n')
            if argv[0] == 'git':
                return self.revision.encode()
            return b''

        def snapshot_local(config, payload):
            snapshot(config, payload)
            metadata = payload / 'recovery.json'
            metadata.write_text(json.dumps({**json.loads(metadata.read_text()),
                                            'recovery_files': ['/root/.config/sops/age/runtime-prod.key']}))

        stream = io.BytesIO()
        with (patch.object(source, 'command', side_effect=command),
              patch.object(source, 'application_receipt', return_value=self.receipt),
              patch.object(source, 'snapshot', side_effect=snapshot_local),
              patch.object(source.time, 'time', return_value=created)):
            manifest = source.export(self.config, stream)
        stream.seek(0)
        directory = self.copied / manifest['id']
        directory.mkdir(mode=0o700)
        (directory / 'manifest.json').write_bytes(stream.readline())
        (directory / 'recovery.age').write_bytes(stream.read())
        (directory / 'receipt.json').write_text(json.dumps(dict(
            schema=1, received=created + 1, sha256=manifest['sha256'],
            verification='ciphertext-size-sha256-over-pinned-ssh; offline-decryption-drill-required')))
        return directory

    def preserve_args(self, **overrides):
        values = dict(store=self.store, scratch=self.scratch, source=self.source, point_id=self.source.name,
                      identity=self.identity, source_bundle=self.bundle, image_lock=self.lock,
                      infrastructure_revision=INFRA_REVISION, staff_revision=self.revision,
                      application_image=self.image)
        values.update(overrides)
        return ['preserve', *(part for name, value in values.items()
                              for part in ('--' + name.replace('_', '-'), str(value)))]

    def cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=30)

    def check(self, digest):
        return self.cli('check', '--store', str(self.store), '--point-id', self.source.name, '--binding-sha256', digest)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_rejected(self, result, message):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.store.glob('.incoming-*')), [])

    def test_check_rejects_invalid_bound_metadata_even_when_hashes_match(self):
        self.assert_success(self.cli(*self.preserve_args()))
        final = self.store / self.source.name
        binding_path = final / 'rollback-binding.json'
        lock_path = final / 'image-lock.json'
        binding = json.loads(binding_path.read_bytes())
        release = binding['release']
        original_lock = lock_path.read_bytes()
        self.identity.unlink()
        shutil.rmtree(self.source)

        duplicate_lock = b'{"astro-app": "unexpected",' + original_lock.lstrip()[1:]
        conflicting_lock = json.dumps(dict(self.images, **{'astro-app': self.image[:-1] + 'f'})).encode()
        for change, lock, expected in (
            (dict(schema=True), original_lock, 'Invalid stored rollback binding'),
            (dict(release=[]), original_lock, 'Invalid stored rollback release'),
            (dict(release=dict(release, infrastructure_revision='main')), original_lock, 'infrastructure revision'),
            (dict(release=dict(release, staff_revision='A' * 40)), original_lock, 'full source revision'),
            (dict(release=dict(release, application_image='latest')), original_lock, 'application GHCR digest'),
            ({}, conflicting_lock, 'differs from the stored image lock'),
            ({}, duplicate_lock, 'Duplicate field in rollback metadata'),
        ):
            with self.subTest(expected=expected):
                lock_path.write_bytes(lock)
                hashes = dict(binding['files'], **{'image-lock.json': hashlib.sha256(lock).hexdigest()})
                contents = json.dumps({**binding, **change, 'files': hashes}).encode()
                binding_path.write_bytes(contents)
                result = self.check(hashlib.sha256(contents).hexdigest())
                self.assert_rejected(result, expected)
                self.assertEqual(result.stdout, '')
                self.assertEqual(binding_path.read_bytes(), contents)
                self.assertEqual(lock_path.read_bytes(), lock)

        lock_path.write_bytes(original_lock)
        duplicate_binding = b'{"schema": 2,' + json.dumps(binding).encode()[1:]
        binding_path.write_bytes(duplicate_binding)
        self.assert_rejected(self.check(hashlib.sha256(duplicate_binding).hexdigest()),
                             'Duplicate field in rollback metadata')

    def test_preserve_rejects_ambiguous_image_lock_without_publishing(self):
        lock = self.lock.read_bytes()
        self.lock.write_bytes(b'{"astro-app": "unexpected",' + lock.lstrip()[1:])
        self.assert_rejected(self.cli(*self.preserve_args()), 'Duplicate field in rollback metadata')
        self.assertEqual(list(self.store.iterdir()), [])
        self.lock.write_bytes(lock)
        self.assert_success(self.cli(*self.preserve_args()))

    def test_exact_retry_and_same_day_source_removal(self):
        report = self.assert_success(self.cli(*self.preserve_args()))
        self.assertEqual(report, self.assert_success(self.cli(*self.preserve_args())))
        final = self.store / self.source.name
        self.assertEqual(set(path.name for path in final.iterdir()),
                         {'recovery.age', 'manifest.json', 'receipt.json',
                          'staff.bundle', 'image-lock.json', 'rollback-binding.json'})
        for path in final.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for name in ('recovery.age', 'manifest.json', 'receipt.json'):
            self.assertEqual((final / name).read_bytes(), (self.source / name).read_bytes())
        self.assertEqual(report['release'], dict(infrastructure_revision=INFRA_REVISION,
                                                staff_revision=self.revision, application_image=self.image))
        self.assert_rejected(self.cli(*self.preserve_args(infrastructure_revision='2' * 40)),
                             'Stored rollback binding differs')
        newer = self.capture(CREATED + 3600)
        self.assertEqual(newer.name[:8], self.source.name[:8])
        shutil.rmtree(self.source)
        self.identity.unlink()
        self.assertEqual(report, self.assert_success(self.check(report['binding_sha256'])))
        self.assertEqual(list(self.copied.iterdir()), [newer])
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assert_rejected(self.check('0' * 64), 'Stored rollback binding differs')
        (final / 'staff.bundle').write_bytes(b'damaged')
        self.assert_rejected(self.check(report['binding_sha256']), 'Stored rollback file differs: staff.bundle')

    def test_rejects_invalid_inputs_and_retries_without_partial_publication(self):
        manifest_file = self.source / 'manifest.json'
        receipt_file = self.source / 'receipt.json'
        manifest, receipt = json.loads(manifest_file.read_bytes()), receipt_file.read_bytes()
        manifest_file.write_text(json.dumps(dict(manifest, environment='test')))
        self.assert_rejected(self.cli(*self.preserve_args()), 'Production manifest does not match')
        manifest_file.write_text(json.dumps(manifest))
        receipt_file.unlink()
        self.assert_rejected(self.cli(*self.preserve_args()), 'Unexpected recovery point files')
        receipt_file.write_text(json.dumps(dict(schema=1, received=CREATED, sha256='0' * 64)))
        self.assert_rejected(self.cli(*self.preserve_args()), 'Collector receipt does not match')
        receipt_file.write_bytes(receipt)
        archive = self.source / 'recovery.age'
        ciphertext = archive.read_bytes()
        archive.write_bytes(ciphertext[:-1] + bytes([ciphertext[-1] ^ 1]))
        self.assert_rejected(self.cli(*self.preserve_args()), 'Production manifest does not match')
        # Transfer metadata can match damaged ciphertext. Authenticated age decryption must still fail.
        corrupt_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        manifest_file.write_text(json.dumps(dict(manifest, sha256=corrupt_sha)))
        receipt_file.write_text(json.dumps(dict(json.loads(receipt), sha256=corrupt_sha)))
        self.assert_rejected(self.cli(*self.preserve_args()), 'Rollback point operation failed')
        archive.write_bytes(ciphertext)
        manifest_file.write_text(json.dumps(manifest))
        receipt_file.write_bytes(receipt)
        self.assert_rejected(self.cli(*self.preserve_args(staff_revision='f' * 40)), 'different application revision')
        self.assert_rejected(self.cli(*self.preserve_args(application_image=self.image[:-1] + 'f')),
                             'different application image')
        self.lock.write_text(json.dumps(dict(self.images, nginx='nginx:latest')))
        self.assert_rejected(self.cli(*self.preserve_args()), 'mutable image reference')
        self.lock.write_text(json.dumps(self.images))
        self.git('commit', '--allow-empty', '-m', 'Different release')
        wrong_bundle = self.root / 'wrong.bundle'
        self.git('bundle', 'create', str(wrong_bundle), 'refs/heads/recovery')
        self.assert_rejected(self.cli(*self.preserve_args(source_bundle=wrong_bundle)), 'Source bundle does not match')
        self.assert_rejected(self.cli(*self.preserve_args(source_bundle=self.identity)),
                             'The offline age identity cannot be a rollback file')
        self.assert_rejected(self.cli(*self.preserve_args(image_lock=self.root / 'missing')), 'operation failed')
        self.assertEqual(list(self.store.iterdir()), [])
        report = self.assert_success(self.cli(*self.preserve_args()))
        self.assert_success(self.check(report['binding_sha256']))

    def test_concurrent_pins_publish_one_binding_and_preserve_any_existing_path(self):
        final = self.store / self.source.name
        final.mkdir(mode=0o700)
        self.assert_rejected(self.cli(*self.preserve_args()), 'Incomplete stored rollback point')
        self.assertEqual(list(final.iterdir()), [])
        final.rmdir()
        argv = [sys.executable, str(SCRIPT), *self.preserve_args()]
        with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
            second = self.cli(*self.preserve_args())
            stdout, stderr = first.communicate(timeout=30)
        self.assertEqual(first.returncode, 0, stderr)
        self.assertEqual(json.loads(stdout), self.assert_success(second))
        self.assertEqual(list(self.store.iterdir()), [final])

    def test_rejects_postgresql_digest_mismatch_against_authenticated_compose(self):
        self.lock.write_text(json.dumps({**self.images, 'postgresql': 'postgres@sha256:' + 'c' * 64}))
        self.assert_rejected(self.cli(*self.preserve_args()), 'PostgreSQL image lock differs from the authenticated backup')
        self.assertEqual(list(self.store.iterdir()), [])
        self.lock.write_text(json.dumps(self.images))
        report = self.assert_success(self.cli(*self.preserve_args()))
        self.assert_success(self.check(report['binding_sha256']))

    def test_rejects_backup_without_a_postgresql_digest(self):
        self.auth_compose.write_text(json.dumps({'services': {'postgresql': {'image': 'postgres:18.7-alpine'}}}))
        point = self.capture(CREATED + 60)
        self.assert_rejected(self.cli(*self.preserve_args(source=point, point_id=point.name)),
                             'Authenticated backup must record a digest-pinned PostgreSQL image')
        self.assertEqual(list(self.store.iterdir()), [])
