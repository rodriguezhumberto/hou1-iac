"""Export validated public CI inputs; never download or execute dependencies."""

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def load(root=ROOT):
    values = json.loads((root / '.github/ci-dependencies.json').read_text())
    if (set(values) != {'images', 'downloads', 'npm'}
            or set(values['images']) != {'nginx'}
            or set(values['downloads']) != {'age', 'sops'}
            or set(values['npm']) != {'playwright-core'}):
        raise ValueError('New CI dependencies require an explicit exporter mapping')
    image = values['images']['nginx']
    if not re.fullmatch(r'nginx:[A-Za-z0-9_][A-Za-z0-9_.-]*@sha256:[a-f0-9]{64}', image):
        raise ValueError('CI Nginx requires a version and SHA256 digest')
    for name, repository in [('age', 'FiloSottile/age'), ('sops', 'getsops/sops')]:
        download = values['downloads'][name]
        if (download['repository'] != repository
                or not re.fullmatch(r'v\d+\.\d+\.\d+', download['version'])
                or not re.fullmatch(r'[a-f0-9]{64}', download['sha256'])):
            raise ValueError(f'Invalid {name} release/checksum pair')
    if not re.fullmatch(r'\d+\.\d+\.\d+', values['npm']['playwright-core']):
        raise ValueError('Playwright requires an exact version')
    return values


def environment(values):
    return {
        'NGINX_IMAGE': values['images']['nginx'],
        'AGE_REPOSITORY': values['downloads']['age']['repository'],
        'AGE_VERSION': values['downloads']['age']['version'],
        'AGE_SHA256': values['downloads']['age']['sha256'],
        'SOPS_REPOSITORY': values['downloads']['sops']['repository'],
        'SOPS_VERSION': values['downloads']['sops']['version'],
        'SOPS_SHA256': values['downloads']['sops']['sha256'],
        'PLAYWRIGHT_VERSION': values['npm']['playwright-core'],
    }


if __name__ == '__main__':
    for key, value in environment(load()).items():
        print(f'{key}={value}')
