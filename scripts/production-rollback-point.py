#!/usr/bin/env python3
"""Preserve and check an explicitly selected production recovery point locally."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

import yaml

from lab_backup_runtime import POINT_FILES, point_files

ROOT = Path(__file__).resolve().parents[1]
ROLES = ROOT / 'ansible/playbooks/roles'
PREPARE = ROLES / 'host_recovery/files/prepare.py'
ARTIFACT = ROLES / 'application_image/files/artifact.py'
IMAGE_LOCK = 'image-lock.json'
FILES = (*POINT_FILES, 'staff.bundle', IMAGE_LOCK)
BINDING = 'rollback-binding.json'
POINT_ID = r'[0-9]{8}T[0-9]{6}Z-[a-f0-9]{12}'
SHA256 = r'[a-f0-9]{64}'
REVISION = r'[a-f0-9]{40}'


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def require(condition, message):
    if not condition:
        raise ValueError(message)


def private_directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            'Use an operator-owned private directory for rollback storage and scratch')
    return path.resolve()


@contextmanager
def regular_file(path):
    # No special files or symlinks, including if an input is replaced during copy.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), 'Expected a regular rollback file')
        yield stream


def digest(path):
    with regular_file(path) as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def unique_json_fields(pairs):
    fields = {}
    for name, value in pairs:
        require(name not in fields, 'Duplicate field in rollback metadata')
        fields[name] = value
    return fields


def verified_json(path, expected, error):
    with regular_file(path) as stream:
        contents = stream.read()
    require(hashlib.sha256(contents).hexdigest() == expected, error)
    return json.loads(contents, object_pairs_hook=unique_json_fields)


def validate_point(path, point_id, archive_hash):
    manifest = json.loads((path / 'manifest.json').read_bytes())
    receipt = json.loads((path / 'receipt.json').read_bytes())
    require(type(manifest.get('schema')) is int and manifest['schema'] == 1
            and manifest.get('environment') == 'production' and manifest.get('id') == point_id
            and type(manifest.get('size')) is int and manifest['size'] > 0
            and manifest['size'] == (path / 'recovery.age').stat().st_size
            and type(manifest.get('created')) is int
            and datetime.fromtimestamp(manifest['created'], timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            == point_id.split('-')[0]
            and manifest.get('sha256') == archive_hash,
            'Production manifest does not match the selected point or ciphertext')
    require(type(receipt.get('schema')) is int and receipt['schema'] == 1
            and type(receipt.get('received')) is int and receipt.get('sha256') == archive_hash,
            'Collector receipt does not match the verified ciphertext')


def verify_payload(stage, scratch, identity, release):
    recovery = load(ROOT / 'scripts/verify-recovery.py')
    prepare = load(PREPARE)
    revision = release['staff_revision']
    with tempfile.TemporaryDirectory(prefix='hou1-rollback-', dir=scratch) as temporary:
        work = Path(temporary)
        payload = work / 'payload'
        report = recovery.verify(stage / 'recovery.age', stage / 'manifest.json', identity, payload, 'production')
        require(report['staff_revision'] == revision, 'Authenticated point has a different application revision')
        metadata = json.loads((payload / 'recovery.json').read_bytes())
        runtime_keys = metadata['recovery_files']
        require(len(runtime_keys) == 1
                and re.fullmatch(r'/root/\.config/sops/age/(?:[a-z0-9-]+\.key|keys\.txt)', runtime_keys[0])
                and (payload / 'host-recovery/0').stat().st_size > 0
                and (payload / 'cms/media').is_dir() and (payload / 'app-config/.env').is_file()
                and (payload / 'app-config/certbot/conf').is_dir(),
                'Authenticated point lacks required production recovery material')
        care_env = payload / 'app-config/.care.env'
        if care_env.exists() or care_env.is_symlink():
            require(care_env.is_file() and not care_env.is_symlink(), 'Invalid saved care environment')
        else:
            require(not prepare.artifact.records_require_care_key(payload / 'cms/database/forms.db'),
                    'Authenticated point lacks a recoverable care environment')
        receipt = prepare.artifact.saved(payload, revision)
        require(receipt is not None and receipt['image'] == release['application_image'],
                'Authenticated point has a different application image')
        image_lock = json.loads((stage / IMAGE_LOCK).read_bytes(), object_pairs_hook=unique_json_fields)
        prepare.validate_image_lock(image_lock, receipt, revision, production=True)
        try:
            saved_compose = yaml.safe_load((payload / 'authentik/compose.yaml').read_bytes())
            saved_postgres = saved_compose['services']['postgresql']['image']
        except (KeyError, TypeError, yaml.YAMLError):
            saved_postgres = None
        match = re.fullmatch(r'(?:docker\.io/library/)?postgres(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?'
                             r'@(sha256:[a-f0-9]{64})', saved_postgres) if isinstance(saved_postgres, str) else None
        require(match is not None, 'Authenticated backup must record a digest-pinned PostgreSQL image')
        require(image_lock['postgresql'] == 'postgres@' + match[1],
                'PostgreSQL image lock differs from the authenticated backup')
        prepare.source_dockerfile(stage / 'staff.bundle', work / 'source.git', revision)


def check(store, point_id, binding_sha256):
    require(re.fullmatch(POINT_ID, point_id), 'Specify an exact production point ID')
    require(re.fullmatch(SHA256, binding_sha256), 'Specify the recorded rollback binding SHA256')
    point = private_directory(store / point_id)
    require({path.name for path in point.iterdir()} == {*FILES, BINDING}, 'Incomplete stored rollback point')
    binding = verified_json(point / BINDING, binding_sha256, 'Stored rollback binding differs')
    require(isinstance(binding, dict) and type(binding.get('schema')) is int and binding['schema'] == 1
            and binding.get('environment') == 'production' and binding.get('point_id') == point_id
            and isinstance(binding.get('files'), dict) and set(binding['files']) == set(FILES),
            'Invalid stored rollback binding')
    release = binding.get('release')
    require(isinstance(release, dict), 'Invalid stored rollback release')
    infrastructure = release.get('infrastructure_revision')
    require(isinstance(infrastructure, str) and re.fullmatch(REVISION, infrastructure),
            'Invalid stored rollback infrastructure revision')
    image = release.get('application_image')
    load(ARTIFACT).validate_reference(image, release.get('staff_revision'))

    hashes = binding['files']
    lock = verified_json(point / IMAGE_LOCK, hashes[IMAGE_LOCK], 'Stored rollback file differs: ' + IMAGE_LOCK)
    require(isinstance(lock, dict) and lock.get('astro-app') == image,
            'Rollback release image differs from the stored image lock')
    for name in FILES:
        if name != IMAGE_LOCK:
            require(digest(point / name) == hashes[name], 'Stored rollback file differs: ' + name)
    validate_point(point, point_id, hashes['recovery.age'])
    return {**binding, 'binding_sha256': binding_sha256}


def bind(point_id, release, files):
    hashes = {name: digest(path) for name, path in files.items()}
    binding = dict(schema=1, environment='production', point_id=point_id, release=release, files=hashes)
    contents = (json.dumps(binding, indent=2, sort_keys=True) + '\n').encode()
    return contents, {**binding, 'binding_sha256': hashlib.sha256(contents).hexdigest()}


def preserve(args):
    require(re.fullmatch(POINT_ID, args.point_id), 'Specify an exact production point ID')
    require(re.fullmatch(REVISION, args.infrastructure_revision)
            and re.fullmatch(REVISION, args.staff_revision), 'Specify the full infrastructure and application commits')
    store, scratch = private_directory(args.store), private_directory(args.scratch)
    source = args.source.resolve()
    require(args.source.name == args.point_id and not args.source.is_symlink()
            and source.name == args.point_id
            and not (source.is_relative_to(store) or store.is_relative_to(source)),
            'Select a copied point outside the separate rollback store by its exact ID')
    point_files(source)
    identity = args.identity.resolve()
    info = args.identity.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077
            and not identity.is_relative_to(store) and not identity.is_relative_to(source),
            'Keep the private offline age identity separate from the point and rollback store')
    require(not scratch.is_relative_to(store), 'Use private verification scratch outside rollback storage')
    inputs = {name: source / name for name in POINT_FILES}
    inputs.update({'staff.bundle': args.source_bundle, IMAGE_LOCK: args.image_lock})
    release = {'infrastructure_revision': args.infrastructure_revision, 'staff_revision': args.staff_revision,
               'application_image': args.application_image}

    # Serialize local writers using the store directory inode. Stage on the same
    # filesystem so the only publication step is a rename of the complete set.
    fd = os.open(store, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        final = store / args.point_id
        if os.path.lexists(final):
            _, requested = bind(args.point_id, release, inputs)
            report = check(store, args.point_id, requested['binding_sha256'])
            os.fsync(fd)
            return report
        with tempfile.TemporaryDirectory(prefix='.incoming-' + args.point_id + '-', dir=store) as temporary:
            stage = Path(temporary)
            for name, path in inputs.items():
                with regular_file(path) as stream, (stage / name).open('xb') as output:
                    require(not os.path.samestat(os.fstat(stream.fileno()), info),
                            'The offline age identity cannot be a rollback file')
                    shutil.copyfileobj(stream, output)
                    output.flush()
                    os.fsync(output.fileno())
            contents, report = bind(args.point_id, release, {name: stage / name for name in FILES})
            validate_point(stage, args.point_id, report['files']['recovery.age'])
            verify_payload(stage, scratch, identity, release)
            with (stage / BINDING).open('xb') as output:
                output.write(contents)
                output.flush()
                os.fsync(output.fileno())
            stage_fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(stage_fd)
            finally:
                os.close(stage_fd)
            require(not os.path.lexists(final), 'Rollback point already exists')
            stage.rename(final)
            os.fsync(fd)
            return report
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    pin = commands.add_parser('preserve', help='authenticate and copy one production point')
    audit = commands.add_parser('check', help='check a stored point against its recorded binding SHA256')
    for command in (pin, audit):
        command.add_argument('--store', type=Path, required=True)
        command.add_argument('--point-id', required=True)
    for name in ('source', 'scratch', 'identity', 'source-bundle', 'image-lock'):
        pin.add_argument('--' + name, type=Path, required=True)
    for name in ('infrastructure-revision', 'staff-revision', 'application-image'):
        pin.add_argument('--' + name, required=True)
    audit.add_argument('--binding-sha256', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        report = (preserve(args) if args.command == 'preserve'
                  else check(private_directory(args.store), args.point_id, args.binding_sha256))
    except ValueError as error:
        parser.exit(1, f'Rollback point validation failed. {error}\n')
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, AttributeError, OverflowError):
        parser.exit(1, 'Rollback point operation failed. Check local files, scratch space, age and Git.\n')
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
