// Run with the pinned Renovate installation used by the dependency workflow.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

const renovateRoot = process.env.RENOVATE_PACKAGE_DIR;
assert.ok(renovateRoot, 'Set RENOVATE_PACKAGE_DIR to the pinned Renovate installation');
const { init } = await import(pathToFileURL(join(renovateRoot, 'dist/logger/index.js')));
await init();
const { GlobalConfig } = await import(pathToFileURL(join(renovateRoot, 'dist/config/global.js')));
GlobalConfig.set({ localDir: fileURLToPath(new URL('..', import.meta.url)) });
const { applyPackageRules } = await import(pathToFileURL(join(renovateRoot, 'dist/util/package-rules/index.js')));
const { applyConstraintsFiltering } = await import(pathToFileURL(join(renovateRoot, 'dist/modules/datasource/common.js')));
const { extractPackageFile } = await import(pathToFileURL(join(renovateRoot, 'dist/modules/manager/github-actions/extract.js')));
const { filterVersions } = await import(pathToFileURL(join(renovateRoot, 'dist/workers/repository/process/lookup/filter.js')));
const { api: npmVersioning } = await import(pathToFileURL(join(renovateRoot, 'dist/modules/versioning/npm/index.js')));
const { parse } = createRequire(join(renovateRoot, 'package.json'))('yaml');
const config = JSON.parse(readFileSync(new URL('../renovate.json', import.meta.url), 'utf8'));
const ciFiles = [
  '.github/workflows/dependencies.yml',
  '.github/workflows/validate.yml',
  '.github/actions/validation-tools/action.yml',
];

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
  for (const packageFile of ciFiles) {
    const document = parse(readFileSync(new URL(`../${packageFile}`, import.meta.url), 'utf8'));
    const steps = [
      ...Object.values(document.jobs ?? {}).flatMap(job => job.steps ?? []),
      ...(document.runs?.steps ?? []),
    ];
    for (const step of steps) {
      if (step.uses?.startsWith('actions/setup-python@')) interpreters.push(step.with['python-version']);
    }
  }
  assert.ok(interpreters.length > 0);
  for (const interpreter of interpreters) assert.equal(dependency.constraints.python, interpreter);
});

test('native CI Python extraction permits baseline patches and excludes newer interpreter minors', async () => {
  const baseline = (await effective('pip_requirements', 'requirements-dev.txt', 'ansible-core')).constraints.python;
  let interpreters = 0;
  for (const packageFile of ciFiles) {
    const content = readFileSync(new URL(`../${packageFile}`, import.meta.url), 'utf8');
    const extracted = await extractPackageFile(content, packageFile, {});
    for (const dependency of (extracted?.deps ?? []).filter(dep => dep.packageName === 'actions/python-versions')) {
      interpreters++;
      const rules = await applyPackageRules({ ...config, ...dependency, manager: 'github-actions', packageFile });
      assert.equal(dependency.currentValue, baseline);
      assert.notEqual(rules.enabled, false, 'Python patch discovery remains enabled');
      assert.deepEqual(filterVersions(rules, '3.12.15', undefined, [
        { version: '3.12.16' }, { version: '3.13.18' }, { version: '3.14.10' }, { version: '3.15.2' },
      ], npmVersioning).map(release => release.version), ['3.12.16']);
      assert.equal(rules.allowedVersions, `${baseline}.x`);
    }
  }
  assert.equal(interpreters, 3, 'every CI interpreter declaration is protected');
});

test('Python filtering does not affect other ecosystems', async () => {
  for (const [manager, packageFile, depName, datasource] of [
    ['github-actions', '.github/workflows/validate.yml', 'actions/checkout', 'github-tags'],
    ['github-actions', '.github/workflows/validate.yml', 'actions/setup-python', 'github-tags'],
    ['github-actions', '.github/workflows/dependencies.yml', 'actions/node-versions', 'github-releases'],
    ['custom.regex', '.github/workflows/dependencies.yml', 'aquasecurity/trivy', 'github-releases'],
    ['ansible-galaxy', 'ansible/requirements.yml', 'community.docker', 'galaxy-collection'],
    ['custom.regex', '.github/ci-dependencies.json', 'nginx', 'docker'],
  ]) {
    const dependency = await effective(manager, packageFile, depName, datasource);
    assert.notEqual(dependency.constraintsFiltering, 'strict');
    assert.equal(dependency.constraints?.python, undefined);
    assert.equal(dependency.allowedVersions, undefined);
  }
});
