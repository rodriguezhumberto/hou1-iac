#!/usr/bin/env python3
"""Validate the fixed application artifact and its deployed/recovery identity."""
import argparse
import base64
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

REPOSITORY = 'ghcr.io/rodriguezhumberto/pearland-paws/app'
SOURCE = 'https://github.com/rodriguezhumberto/pearland-paws'
RELEASE_WORKFLOW = '.github/workflows/validate.yml'
ED25519_SPKI_PREFIX = bytes.fromhex('302a300506032b6570032100')


def validate_reference(image, revision):
    if (not isinstance(image, str)
            or not re.fullmatch(re.escape(REPOSITORY) + r'@sha256:[a-f0-9]{64}', image)
            or not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}', revision)):
        raise ValueError('Require the application GHCR digest and full source revision')


def validate_receipt(receipt, revision):
    fields = {'schema', 'image', 'revision', 'platform', 'image_id'}
    signed = isinstance(receipt, dict) and receipt.get('schema') == 2
    if (not isinstance(receipt, dict)
            or set(receipt) != (fields | {'provenance'} if signed else fields)
            or type(receipt['schema']) is not int or receipt['schema'] not in (1, 2)
            or receipt['revision'] != revision
            or receipt['platform'] != 'linux/amd64'
            or not isinstance(receipt['image_id'], str)
            or not re.fullmatch(r'sha256:[a-f0-9]{64}', receipt['image_id'])):
        raise ValueError('Invalid saved application image receipt')
    validate_reference(receipt['image'], revision)
    if signed:
        provenance_signature(receipt['provenance'], receipt['image'], revision)
    return receipt


def provenance_signature(proof, image, revision):
    validate_reference(image, revision)
    if not isinstance(proof, dict) or set(proof) != {'statement', 'signature'}:
        raise ValueError('A signed production release proof is required')
    statement = proof['statement']
    expected = {
        'schema': 1, 'image': image, 'revision': revision, 'platform': 'linux/amd64',
        'repository': SOURCE.removeprefix('https://github.com/'), 'workflow': RELEASE_WORKFLOW,
        'ref': 'refs/heads/main', 'event': 'workflow_dispatch',
    }
    if (not isinstance(statement, dict) or set(statement) != set(expected) | {'run_id', 'run_attempt'}
            or type(statement['schema']) is not int
            or any(statement[key] != value for key, value in expected.items())
            or any(not isinstance(statement[key], str) or not re.fullmatch(r'[1-9][0-9]{0,19}', statement[key])
                   for key in ('run_id', 'run_attempt'))):
        raise ValueError('Release proof does not match the selected image, commit and production workflow')
    signature = proof['signature']
    match = (isinstance(signature, str)
             and re.fullmatch(r'vault:(v[1-9][0-9]{0,8}):([A-Za-z0-9+/]{86}==)', signature))
    if not match:
        raise ValueError('Invalid release signature format')
    return match[1], base64.b64decode(match[2], validate=True)


def verify_provenance(proof, keys, image, revision):
    version, signature = provenance_signature(proof, image, revision)
    key = keys.get(version) if isinstance(keys, dict) else None
    if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9+/]{43}=', key):
        raise ValueError('Release signing key version is not in the trusted key ring')
    with tempfile.TemporaryDirectory(prefix='hou1-release-') as directory:
        message, sig, public_key = (Path(directory) / name for name in ('statement', 'signature', 'public.der'))
        message.write_bytes(json.dumps(proof['statement'], sort_keys=True, separators=(',', ':')).encode())
        sig.write_bytes(signature)
        public_key.write_bytes(ED25519_SPKI_PREFIX + base64.b64decode(key, validate=True))
        result = subprocess.run(
            ['openssl', 'pkeyutl', '-verify', '-pubin', '-keyform', 'DER', '-inkey', str(public_key),
             '-rawin', '-in', str(message), '-sigfile', str(sig)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
        )
        if result.returncode != 0:
            raise ValueError('Release signature verification failed')


def verify_receipt_provenance(receipt, keys, required=False):
    if receipt and receipt['schema'] == 2:
        verify_provenance(receipt['provenance'], keys, receipt['image'], receipt['revision'])
    elif required:
        raise ValueError('Production recovery requires a signed application image')


def production_provenance_required(request):
    required = request.get('application_image_require_provenance', False)
    if type(required) is not bool:
        raise ValueError('Application image provenance policy must be boolean')
    return request['environment'] == 'production' and required


def run(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=900)


def records_require_care_key(database):
    database = Path(database)
    if not database.is_file():
        return False
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        return any(
            db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            and db.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()
            for table in ('care_records', 'care_requests', 'care_showcase_links',
                          'care_intake_payloads', 'care_contact_payloads')
        ) or bool(
            db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='care_questionnaire_invites'").fetchone()
            and db.execute('SELECT 1 FROM care_questionnaire_invites WHERE secret IS NOT NULL LIMIT 1').fetchone()
        )


def verify_care_schema(database, labels):
    database = Path(database)
    if not database.exists():
        return
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='care_schema'").fetchone():
            return
        version, = db.execute('SELECT max(version) FROM care_schema').fetchone()
    maximum = labels.get('io.staff-app.care-schema-max', '')
    if version is not None and version >= 5 and (
            not re.fullmatch('[0-9]{1,9}', maximum) or int(maximum) < version):
        raise ValueError('Selected image cannot establish support for the database care schema')


def verify(image, revision, pull=False, database=None):
    validate_reference(image, revision)
    if pull:
        run('docker', 'pull', '--platform', 'linux/amd64', image)
    info, = json.loads(run('docker', 'image', 'inspect', image))
    labels = info['Config'].get('Labels') or {}
    if (info['Architecture'] != 'amd64' or info['Os'] != 'linux'
            or image not in info.get('RepoDigests', [])
            or labels.get('org.opencontainers.image.revision') != revision
            or labels.get('org.opencontainers.image.source') != SOURCE
            or labels.get('io.pearlandpaws.staff-offboarding-schema') != '1'
            or info['Config']['User'] != 'appuser'):
        raise ValueError('Application image does not match the selected source and runtime contract')
    return validate_receipt(dict(schema=1, image=image, revision=revision,
                                 platform='linux/amd64', image_id=info['Id']), revision)


def source_directory(root, source_root=None):
    """Use explicit or recorded checkout paths; older runtimes remain Git roots."""
    root = Path(root)
    intent = root / '.application-source-pending.json'
    if intent.exists() or intent.is_symlink():
        raise ValueError('Complete the pending application source installation before backup')
    marker = root / 'application-source.json'
    if marker.is_symlink():
        raise ValueError('Application source record must be a regular file')
    if marker.exists():
        if (not marker.is_file() or marker.stat().st_uid != os.geteuid()
                or marker.stat().st_mode & 0o022):
            raise ValueError('Application source record has unsafe ownership')
        record = json.loads(marker.read_text())
        if (record.get('schema') != 1 or not isinstance(record.get('source_root'), str)
                or not re.fullmatch(r'[a-f0-9]{40}', record.get('revision', ''))):
            raise ValueError('Invalid application source record')
        source_root = source_root or record['source_root']
    source = Path(source_root) if source_root is not None else root
    if (not source.is_absolute() or '..' in source.parts or source.is_symlink()
            or any(parent.is_symlink() for parent in source.parents)):
        raise ValueError('Application source must be an absolute regular checkout path')
    return source


def running(root, source_root=None):
    root = Path(root)
    path = root / 'application-image.json'
    if not path.exists():
        # Existing source-built backups retain their original recovery method.
        # A digest-deployed container without its receipt must fail closed.
        container, = run('docker', 'compose', '--project-directory', str(root),
                         'ps', '--all', '-q', 'astro-app').decode().split()
        info, = json.loads(run('docker', 'inspect', container))
        if '@sha256:' in info['Config']['Image']:
            raise ValueError('Digest deployment is missing its application image receipt')
        return None
    revision = run('git', '-C', str(source_directory(root, source_root)), 'rev-parse', 'HEAD').decode().strip()
    receipt = validate_receipt(json.loads(path.read_text()), revision)
    validate_compose(root, receipt)
    expected = {key: value for key, value in receipt.items() if key != 'provenance'}
    if verify(receipt['image'], revision) != {**expected, 'schema': 1}:
        raise ValueError('Saved application receipt differs from the installed artifact')
    container, = run('docker', 'compose', '--project-directory', str(root),
                     'ps', '--all', '-q', 'astro-app').decode().split()
    info, = json.loads(run('docker', 'inspect', container))
    if info['Image'] != receipt['image_id'] or info['Config']['Image'] != receipt['image']:
        raise ValueError('Running application differs from the recorded artifact')
    return receipt


def verify_saved(receipt, revision, pull=False, keys=None, require_provenance=False):
    """Verify the portable digest and record this Docker engine's local ID.

    Classic Docker reports the config digest as Id; its containerd image store
    can report the manifest digest. Both must resolve the saved manifest and
    pass the same source, platform and runtime checks.
    """
    validate_receipt(receipt, revision)
    verify_receipt_provenance(receipt, keys, required=require_provenance)
    local = verify(receipt['image'], revision, pull=pull)
    if receipt['schema'] == 2:
        return {**local, 'schema': 2, 'provenance': receipt['provenance']}
    return local


def validate_compose(root, receipt):
    import yaml
    root = Path(root)
    service = yaml.safe_load((root / 'docker-compose.yml').read_text())['services']['astro-app']
    override = yaml.safe_load((root / 'docker-compose.override.yml').read_text()) or {}
    extra = override.get('services', {}).get('astro-app', {})
    if (service.get('image') != receipt['image'] or 'build' in service
            or 'build' in extra or extra.get('image', receipt['image']) != receipt['image']):
        raise ValueError('Saved Compose configuration contradicts the application receipt')


def saved(payload, revision):
    """Reject incomplete or contradictory digest-backed recovery metadata."""
    import yaml
    payload = Path(payload)
    metadata = json.loads((payload / 'recovery.json').read_text())
    path = payload / 'app-config/application-image.json'
    service = yaml.safe_load((payload / 'app-config/docker-compose.yml').read_text())['services']['astro-app']
    if 'application_image' not in metadata:
        if path.exists() or '@sha256:' in service.get('image', ''):
            raise ValueError('Digest-backed recovery is missing its authenticated artifact metadata')
        return None
    receipt = validate_receipt(metadata['application_image'], revision)
    if not path.is_file() or json.loads(path.read_text()) != receipt:
        raise ValueError('Saved application receipt contradicts the recovery metadata')
    validate_compose(payload / 'app-config', receipt)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--pull', action='store_true')
    parser.add_argument('--database', type=Path)
    parser.add_argument('--provenance-only', action='store_true')
    args = parser.parse_args()
    try:
        if args.provenance_only:
            provided = json.load(sys.stdin)
            verify_provenance(provided['provenance'], provided['keys'], args.image, args.revision)
            print(json.dumps(provided['provenance']))
        else:
            print(json.dumps(verify(args.image, args.revision, args.pull, args.database)))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        if args.provenance_only:
            parser.exit(1, 'Production release proof could not be verified for the selected image.\n')
        if str(error) == 'Selected image cannot establish support for the database care schema':
            parser.exit(1, str(error) + '. Select a compatible image or use a paired encrypted restore.\n')
        parser.exit(1, 'Application artifact verification failed; no build or replacement was attempted.\n')
    except Exception:
        parser.exit(1, 'Application artifact verification failed; no build or replacement was attempted.\n')
