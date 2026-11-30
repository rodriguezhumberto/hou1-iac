"""List public repository image defaults without Ansible, secrets or host access."""

import argparse
import json
from pathlib import Path
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
VARIABLE = re.compile(r'{{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*}}')
IMAGE = re.compile(
    r'(?:[a-z0-9.-]+:[0-9]+/)?[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)*(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}(?:@sha256:[a-f0-9]{64})?|@sha256:[a-f0-9]{64})'
)


def resolve(value, variables, active=()):
    """Substitute scalar variable names only; never evaluate Jinja expressions."""
    if not isinstance(value, str):
        raise ValueError('Image references must be strings')

    def substitute(match):
        name = match[1]
        if name in active or name not in variables:
            raise ValueError(f'Unresolved or cyclic image variable: {name}')
        item = variables[name]
        if not isinstance(item, (str, int, float)) or isinstance(item, bool):
            raise ValueError(f'Image variable is not a scalar: {name}')
        return resolve(str(item), variables, (*active, name))

    result = VARIABLE.sub(substitute, value)
    if any(char in result for char in '{}$'):
        raise ValueError('Unsupported expression in image reference')
    return result


def validate_image(value):
    if not IMAGE.fullmatch(value):
        raise ValueError('Image must have an explicit tag or SHA256 digest')
    return value


def collect(root=ROOT):
    sources = sorted((root / 'ansible/playbooks/roles').glob('*/defaults/main.yml'))
    if not sources:
        raise ValueError('No role defaults found')
    shared = root / 'ansible/inventory/group_vars/all/vars.yml'
    variables, owners = {}, {}
    for source in [*sources, shared]:
        values = yaml.safe_load(source.read_text())
        if not isinstance(values, dict):
            raise ValueError(f'Expected a variable mapping: {source.relative_to(root)}')
        for key, value in values.items():
            if source != shared and key in variables and variables[key] != value:
                raise ValueError(f'Conflicting role defaults: {key}')
            variables[key], owners[key] = value, str(source.relative_to(root))

    records = []

    def add(name, value, source):
        try:
            image = validate_image(resolve(value, variables))
        except ValueError as error:
            raise ValueError(f'{source}: {name}: {error}') from error
        records.append({'source': source, 'variable': name, 'image': image})

    for key, value in sorted(variables.items()):
        if key.endswith('_image'):
            add(key, value, owners[key])
        elif key.endswith('_images'):
            if not isinstance(value, dict) or not value:
                raise ValueError(f'Expected a nonempty image mapping: {key}')
            for name, image in sorted(value.items()):
                add(f'{key}.{name}', image, owners[key])

    ci = root / '.github/ci-dependencies.json'
    if ci.exists():
        for name, image in json.loads(ci.read_text())['images'].items():
            add(f'images.{name}', image, str(ci.relative_to(root)))
    if not records:
        raise ValueError('No image defaults found')
    return sorted(records, key=lambda record: (record['source'], record['variable']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--format', choices=['json', 'images'], default='json')
    args = parser.parse_args()
    try:
        records = collect()
    except (ValueError, OSError, KeyError, yaml.YAMLError) as error:
        parser.exit(1, f'Dependency inventory failed: {error}\n')
    if args.format == 'images':
        print('\n'.join(sorted({record['image'] for record in records})))
    else:
        json.dump({'scope': 'public-repository-defaults', 'images': records}, sys.stdout, indent=2)
        print()


if __name__ == '__main__':
    main()
