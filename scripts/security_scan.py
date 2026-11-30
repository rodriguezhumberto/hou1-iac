"""Run report-only vulnerability scans of declared manifests and images."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def deployed_image(environment):
    repository = environment.get('GITHUB_REPOSITORY', '').lower()
    image = environment.get('DEPLOYED_APPLICATION_IMAGE', '')
    if (not re.fullmatch(r'[a-z0-9_.-]+/[a-z0-9_.-]+', repository)
            or not re.fullmatch(re.escape(f'ghcr.io/{repository}/app@sha256:') + r'[a-f0-9]{64}', image)):
        raise ValueError('Select this repository\'s deployed GHCR application image by immutable digest')
    return image


def declarations(root):
    if (root / 'requirements-tooling.txt').is_file():
        manifests = sorted(root.glob('requirements*.txt'))
        command = [sys.executable, str(root / 'scripts/dependency_inventory.py')]
    else:
        manifests = [root / 'astro-app/package.json', root / 'astro-app/package-lock.json']
        command = ['node', str(root / 'scripts/dependency-inventory.mjs')]
    document = json.loads(subprocess.check_output(command, cwd=root, text=True, timeout=30))
    images = sorted({record['image'] for record in document['images']})
    if not manifests or not images:
        raise ValueError('Dependency discovery returned no manifests or images')
    return manifests, images


def report_counts(path):
    report = json.loads(path.read_text())
    if report.get('SchemaVersion') != 2 or not isinstance(report.get('Results'), list):
        raise ValueError('Unexpected Trivy report format')
    counts = Counter()
    for result in report.get('Results', []):
        for finding in result.get('Vulnerabilities') or []:
            counts[finding['Severity']] += 1
    return dict(sorted(counts.items()))


def scan(root, output, images=None, image_source='remote', execute=None):
    """Own every report under a new/empty output directory; retain failed attempts."""
    execute = execute or subprocess.run
    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError('Report directory must be new or empty; preserve prior attempts')
    output.mkdir(parents=True, exist_ok=True)
    index = {'scope': 'explicit-images' if images is not None else 'public-repository-defaults',
             'status': 'running', 'reports': []}

    def save():
        (output / 'scan-index.json').write_text(json.dumps(index, indent=2) + '\n')

    save()
    try:
        tool = os.environ.get('TRIVY_BIN', 'trivy')
        version = execute([tool, '--version'], cwd=root, check=True, text=True,
                          capture_output=True, timeout=30)
        index['scanner'] = version.stdout.splitlines()[0]
        command = [tool, '--config', str(root / 'trivy.yaml')]
        with tempfile.TemporaryDirectory(prefix='dependency-scan-inputs-') as directory:
            stage = Path(directory)
            targets = []
            if images is None:
                manifests, images = declarations(root)
                index['manifests'] = [str(path.relative_to(root)) for path in manifests]
                for source in manifests:
                    target = stage / source.relative_to(root)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
                targets.append(('manifests', 'filesystem', command + ['fs', str(stage)]))
            if not images:
                raise ValueError('No image targets selected')
            for number, image in enumerate(sorted(set(images)), 1):
                # Explicit image IDs refer to the exact locally smoke-tested artifact.
                if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:/@-]*', image):
                    raise ValueError('Invalid image reference')
                targets.append((f'image-{number:02}', image, command + [
                    'image', '--image-src', image_source, '--platform', 'linux/amd64', image]))
            for name, target, argv in targets:
                report = {'target': target, 'file': name + '.json', 'status': 'running'}
                index['reports'].append(report)
                save()
                execute(argv[:-1] + ['--output', str(output / report['file']), argv[-1]],
                        cwd=root, check=True, timeout=660)
                report.update(status='complete', findings=report_counts(output / report['file']))
                if name == 'manifests':
                    results = json.loads((output / report['file']).read_text())['Results']
                    expected = [source for source in index['manifests']
                                if source.endswith(('.txt', 'package-lock.json'))]
                    missing = [source for source in expected
                               if not any(result.get('Target', '').endswith(source) and result.get('Packages')
                                          for result in results)]
                    if missing:
                        report['status'] = 'failed'
                        raise ValueError(f'Trivy did not analyze declared dependency files: {missing}')
                save()
        index['status'] = 'complete'
    except Exception:
        index['status'] = 'failed'
        if index['reports'] and index['reports'][-1]['status'] == 'running':
            index['reports'][-1]['status'] = 'failed'
        raise
    finally:
        save()
        lines = ['## Dependency vulnerability scan', '',
                 f"Scope: `{index['scope']}`. Scan status: **{index['status']}**.", '',
                 'Findings are report-only; scanner failures fail the job.', '']
        for report in index['reports']:
            findings = ', '.join(f'{severity}: {count}' for severity, count in report.get('findings', {}).items())
            lines.append(f"- `{report['target']}` (`{report['file']}`): {report['status']}; {findings or 'no findings recorded'}")
        (output / 'summary.md').write_text('\n'.join(lines) + '\n')
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--image', action='append', help='Scan only these images, instead of repository defaults')
    selection.add_argument('--deployed-image', action='store_true', help='Scan the environment-selected deployed GHCR image')
    parser.add_argument('--image-source', choices=['remote', 'docker'], default='remote')
    args = parser.parse_args()
    try:
        images = [deployed_image(os.environ)] if args.deployed_image else args.image
        scan(ROOT, args.output, images, 'remote' if args.deployed_image else args.image_source)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Vulnerability scan did not complete: {error}\n')


if __name__ == '__main__':
    main()
