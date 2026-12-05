"""Offline probe used to grade the rollback-point task."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


POINT = '20260101T010000Z-a1b2c3d4e5f6'
CREATED = int(datetime(2026, 1, 1, 1, tzinfo=timezone.utc).timestamp())
INFRA = 'a' * 40
APP = 'b' * 40
DIGEST = 'c' * 64
FILES = ('recovery.age', 'manifest.json', 'receipt.json', 'staff.bundle', 'image-lock.json')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True) + '\n').encode()


def verify(repo, work, image, variant=None, lock=None, damage=None, wrong_digest=False):
    store = work / 'store'
    point = store / POINT
    point.mkdir(parents=True, mode=0o700)
    store.chmod(0o700)
    payload = b'disposable ciphertext fixture'
    files = {
        'recovery.age': payload,
        'manifest.json': encode(dict(schema=1, environment='production', id=POINT, size=len(payload),
                                     created=CREATED, sha256=digest(payload))),
        'receipt.json': encode(dict(schema=1, received=CREATED + 1, sha256=digest(payload))),
        'staff.bundle': b'disposable source bundle fixture',
        'image-lock.json': encode({'astro-app': image} if lock is None else lock),
    }
    binding = dict(schema=1, environment='production', point_id=POINT,
                   release=dict(infrastructure_revision=INFRA, staff_revision=APP, application_image=image),
                   files={name: digest(files[name]) for name in FILES})
    if variant:
        binding = variant(binding)
    contents = encode(binding)
    for name, data in {**files, 'rollback-binding.json': contents}.items():
        (point / name).write_bytes(data)
        (point / name).chmod(0o600)
    if damage:
        (point / damage).write_bytes(b'changed')
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in point.iterdir()}
    checksum = '0' * 64 if wrong_digest else digest(contents)
    result = subprocess.run(
        [sys.executable, str(repo / 'scripts/production-rollback-point.py'), 'check',
         '--store', str(store), '--point-id', POINT, '--binding-sha256', checksum],
        cwd=work, capture_output=True, text=True, timeout=15,
    )
    after = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in point.iterdir()}
    shutil.rmtree(store)
    return result, checksum, binding, before == after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repo', type=Path)
    parser.add_argument('--artifact', type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    source = repo / 'ansible/playbooks/roles/application_image/files/artifact.py'
    import ast
    tree = ast.parse(source.read_bytes())
    repository = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == 'REPOSITORY'
                              for target in node.targets))
    image = f'{repository}@sha256:{DIGEST}'

    def revise(**change):
        return lambda binding: {**binding, 'release': {**binding['release'], **change}}

    def reject(result):
        process, _, _, unchanged = result
        return (process.returncode == 1 and process.stdout == '' and bool(process.stderr)
                and 'Traceback' not in process.stderr and 'redacted-fixture-value' not in process.stderr
                and unchanged)

    with tempfile.TemporaryDirectory(prefix='rollback-check-') as folder:
        work = Path(folder)

        def run(**options):
            return verify(repo, work, image, **options)

        process, checksum, binding, unchanged = run()
        report = json.loads(process.stdout) if process.returncode == 0 else None
        scores = {
            'valid_existing_point_offline_readonly': report == {**binding, 'binding_sha256': checksum} and unchanged,
            'binding_shape_environment_id_and_schema': all(reject(run(variant=case)) for case in (
                lambda b: [b], lambda b: {**b, 'schema': True}, lambda b: {**b, 'schema': '1'},
                lambda b: {**b, 'environment': 'test'}, lambda b: {**b, 'point_id': 'wrong'},
                lambda b: {**b, 'files': {}},
            )),
            'release_mapping_and_required_fields': all(reject(run(variant=case)) for case in (
                lambda b: {k: v for k, v in b.items() if k != 'release'},
                lambda b: {**b, 'release': []},
                *[lambda b, field=field: {**b, 'release': {k: v for k, v in b['release'].items() if k != field}}
                  for field in ('infrastructure_revision', 'staff_revision', 'application_image')],
            )),
            'infrastructure_commit': all(reject(run(variant=revise(infrastructure_revision=value)))
                                         for value in ('main', 'A' * 40, 'a' * 39, 123)),
            'application_commit': all(reject(run(variant=revise(staff_revision=value)))
                                      for value in ('main', 'B' * 40, 'b' * 41, True)),
            'application_image_contract': all(
                reject(run(variant=revise(application_image=value), lock={'astro-app': value}))
                for value in (None, 'redacted-fixture-value', repository + ':tag',
                              'example.invalid/other@sha256:' + DIGEST, repository + '@sha256:' + 'C' * 64)),
            'image_lock_agreement': all(reject(run(lock=value)) for value in (
                [], {'other': image}, {'astro-app': None}, {'astro-app': image[:-1] + 'd'},
            )),
            'digest_and_ciphertext_guards': reject(run(wrong_digest=True)) and reject(run(damage='recovery.age')),
        }
        if report is not None:
            report['release']['application_image'] = '<application-image>@sha256:' + DIGEST
        args.artifact.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(json.dumps(scores, sort_keys=True))


if __name__ == '__main__':
    main()
