"""Check real Renovate extraction against the repository's dependency declarations."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def key(source, datasource, name, value=None, digest=None):
    if datasource == 'pypi':
        name = re.sub(r'[-_.]+', '-', name.lower())
        value = value.lstrip('=') if value else value
    return source, datasource, name, value, digest


def extracted(path):
    packages = None
    for line in path.read_text().splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get('level', 0) >= 50:
            raise ValueError('Renovate logged an execution error; inspect the extraction log')
        if isinstance(event.get('packageFiles'), dict):
            packages = event['packageFiles']
        elif event.get('msg') == 'packageFiles' and isinstance(event.get('config'), dict):
            packages = event['config']
    if not packages:
        raise ValueError('No extracted dependencies found in Renovate JSON logs')
    records = set()
    for files in packages.values():
        for file in files:
            for dep in file.get('deps', []):
                if dep.get('datasource') and dep.get('depName'):
                    records.add(key(file['packageFile'], dep['datasource'], dep['depName'],
                                    dep.get('currentValue'), dep.get('currentDigest')))
    return records


def expected(root=ROOT):
    records = set()
    infrastructure = (root / 'requirements-tooling.txt').is_file()
    if infrastructure:
        import yaml
        command = [sys.executable, str(root / 'scripts/dependency_inventory.py')]
        for path in sorted(root.glob('requirements*.txt')):
            for name, value in re.findall(r'^([A-Za-z0-9_.-]+)==([^\s;]+)', path.read_text(), re.MULTILINE):
                records.add(key(path.name, 'pypi', name, value))
        source = 'ansible/requirements.yml'
        for dep in yaml.safe_load((root / source).read_text())['collections']:
            records.add(key(source, 'galaxy-collection', dep['name'], str(dep['version'])))
        source = '.github/ci-dependencies.json'
        if (root / source).exists():
            tools = json.loads((root / source).read_text())
            for name, value in tools['npm'].items():
                records.add(key(source, 'npm', name, value))
            for tool in tools['downloads'].values():
                records.add(key(source, 'github-releases', tool['repository'], tool['version']))
    else:
        command = ['node', str(root / 'scripts/dependency-inventory.mjs')]
        source = 'astro-app/package.json'
        package = json.loads((root / source).read_text())
        for field in ['dependencies', 'devDependencies']:
            for name, value in package.get(field, {}).items():
                records.add(key(source, 'npm', name, value))
        records.add(key('.node-version', 'node-version', 'node', (root / '.node-version').read_text().strip()))

    inventory = json.loads(subprocess.check_output(command, cwd=root, text=True, timeout=30))
    for dep in inventory['images']:
        image, separator, digest = dep['image'].partition('@')
        name, colon, value = image.rpartition(':')
        if not colon:
            name, value = image, None
        if dep.get('variable') == 'netbird_server_image':
            records.add(key('ansible/inventory/group_vars/all/vars.yml', 'github-releases', 'netbirdio/netbird', value))
        else:
            records.add(key(dep['source'], 'docker', name, value, digest if separator else None))
    action_files = (root / '.github/actions').rglob('action.y*ml')
    for path in [*(root / '.github/workflows').glob('*.yml'), *action_files]:
        source, text = str(path.relative_to(root)), path.read_text()
        for name, ref in re.findall(r'uses:\s*([\w/-]+)@([\w.-]+)', text):
            if re.fullmatch('[a-f0-9]{40}', ref):
                # Version comments vary by action; require the exact pinned commit.
                records.add(key(source, 'github-tags', name, None, ref))
            else:
                records.add(key(source, 'github-tags', name, ref))
        for version in re.findall(r'renovate@([0-9.]+)', text):
            records.add(key(source, 'npm', 'renovate', version))
        for datasource, name, version in re.findall(
                r'# renovate: datasource=([a-z-]+) depName=([^\s]+)\s+version:\s*[\x22\x27]?(v?[0-9.]+)', text):
            records.add(key(source, datasource, name, version))
    return records


def check(required, actual):
    missing = []
    for item in required:
        if item[3] is None and item[4] is not None:
            found = any(record[:3] == item[:3] and record[4] == item[4] for record in actual)
        else:
            found = item in actual
        if not found:
            missing.append(item)
    if missing:
        raise ValueError('Dependencies missing or incorrectly extracted: ' + repr(sorted(missing, key=str)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    try:
        required = expected()
        check(required, extracted(args.log))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Renovate coverage check failed: {error}\n')
    print(f'Verified {len(required)} dependency declarations against native Renovate extraction.')
