// Run with the pinned Renovate installation used by the dependency workflow.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

const renovateRoot = process.env.RENOVATE_PACKAGE_DIR;
assert.ok(renovateRoot, 'Set RENOVATE_PACKAGE_DIR to the pinned Renovate installation');
const { init } = await import(pathToFileURL(join(renovateRoot, 'dist/logger/index.js')));
await init();
const { applyPackageRules } = await import(pathToFileURL(join(renovateRoot, 'dist/util/package-rules/index.js')));
const { applyConstraintsFiltering } = await import(pathToFileURL(join(renovateRoot, 'dist/modules/datasource/common.js')));
const { parse } = createRequire(join(renovateRoot, 'package.json'))('yaml');
const config = JSON.parse(readFileSync(new URL('../renovate.json', import.meta.url), 'utf8'));

function effective(manager, packageFile, depName, datasource = 'pypi') {
  return applyPackageRules({ ...config, manager, packageFile, depName, packageName: depName, datasource });
}

function versions(config, releases) {
  return applyConstraintsFiltering({ releases: structuredClone(releases) }, config).releases.map(release => release.version);
}

test('Ansible releases requiring Python 3.13 are excluded; compatible releases remain available', async () => {
  const dependency = await effective('pip_requirements', 'requirements-dev.txt', 'ansible-core');
  assert.deepEqual(versions(dependency, [
    { version: '2.19.11', constraints: { python: ['>=3.11'] } },
    { version: '2.21.6', constraints: { python: ['>=3.12'] } },
    { version: '2.22.0', constraints: { python: ['>=3.13'] } },
  ]), ['2.19.11', '2.21.6']);
});

test('tooling releases use the same filter, while missing Python metadata still reaches CI', async () => {
  const dependency = await effective('pip_requirements', 'requirements-tooling.txt', 'ruff');
  assert.deepEqual(versions(dependency, [
    { version: '1.0.0', constraints: { python: ['>=3.12,<3.13'] } },
    { version: '1.1.0', constraints: { python: ['>=3.13'] } },
    { version: '1.2.0', constraints: { python: ['<3.12'] } },
    { version: '1.3.0' },
  ]), ['1.0.0', '1.3.0']);
});

test('the Python baseline agrees with all CI interpreter declarations', async () => {
  const dependency = await effective('pip_requirements', 'requirements-dev.txt', 'ansible-core');
  const interpreters = [];
  for (const filename of ['dependencies.yml', 'validate.yml']) {
    const workflow = parse(readFileSync(new URL(`../.github/workflows/${filename}`, import.meta.url), 'utf8'));
    for (const job of Object.values(workflow.jobs)) {
      for (const step of job.steps ?? []) {
        if (step.uses?.startsWith('actions/setup-python@')) interpreters.push(step.with['python-version']);
      }
    }
  }
  assert.ok(interpreters.length > 0);
  for (const interpreter of interpreters) assert.equal(dependency.constraints.python, interpreter);
});

test('Python filtering does not affect other ecosystems', async () => {
  for (const [manager, packageFile, depName, datasource] of [
    ['github-actions', '.github/workflows/validate.yml', 'actions/checkout', 'github-tags'],
    ['ansible-galaxy', 'ansible/requirements.yml', 'community.docker', 'galaxy-collection'],
    ['custom.regex', '.github/ci-dependencies.json', 'nginx', 'docker'],
  ]) {
    const dependency = await effective(manager, packageFile, depName, datasource);
    assert.notEqual(dependency.constraintsFiltering, 'strict');
    assert.equal(dependency.constraints?.python, undefined);
  }
});
