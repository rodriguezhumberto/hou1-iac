// Exercise release inputs with the dependency workflow's pinned Renovate package.
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, test } from 'node:test';
import { pathToFileURL } from 'node:url';

const renovateRoot = process.env.RENOVATE_PACKAGE_DIR;
assert.ok(renovateRoot, 'Set RENOVATE_PACKAGE_DIR to the pinned Renovate installation');
const load = path => import(pathToFileURL(join(renovateRoot, path)));
const { init } = await load('dist/logger/index.js');
await init();
const { GlobalConfig } = await load('dist/config/global.js');
const { applyPackageRules } = await load('dist/util/package-rules/index.js');
const { extractPackageFile } = await load('dist/modules/manager/github-actions/extract.js');
const { doAutoReplace } = await load('dist/workers/repository/update/branch/auto-replace.js');
const { parse } = createRequire(join(renovateRoot, 'package.json'))('yaml');
const config = JSON.parse(readFileSync(new URL('../renovate.json', import.meta.url), 'utf8'));
const scratch = mkdtempSync(join(tmpdir(), 'renovate-release-inputs-'));
GlobalConfig.set({ localDir: scratch });
after(() => rmSync(scratch, { recursive: true, force: true }));

function effective(manager, datasource, depName, depType) {
  return applyPackageRules({ ...config, manager, datasource, depName, packageName: depName, depType });
}

test('release-version declarations stay enabled without commit digest pins', async () => {
  for (const manager of ['github-actions', 'custom.regex']) {
    const dependency = await effective(manager, 'github-releases', 'aquasecurity/trivy', 'uses-with');
    assert.equal(dependency.pinDigests, false);
    assert.notEqual(dependency.enabled, false);
  }
});

test('Trivy version updates survive native replacement and workflow parsing', async () => {
  // Fixture release values exercise replacement without requesting a real upgrade.
  const content = `jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: aquasecurity/setup-trivy@81e514348e19b6112ce2a7e3ecbafe19c1e1f567 # v0.3.1
        with:
          version: v0.76.2
`;
  const packageFile = '.github/workflows/release-input-fixture.yml';
  const extracted = await extractPackageFile(content, packageFile, {});
  const depIndex = extracted.deps.findIndex(dep => dep.depName === 'aquasecurity/trivy');
  assert.ok(depIndex >= 0);
  const dep = extracted.deps[depIndex];
  const rules = await effective('github-actions', dep.datasource, dep.depName, dep.depType);
  assert.equal(rules.pinDigests, false);
  const updated = await doAutoReplace({
    ...dep, manager: 'github-actions', packageFile, depIndex, newValue: 'v0.76.3',
  }, content, false);
  const step = parse(updated).jobs.scan.steps[0];
  assert.equal(step.with.version, 'v0.76.3');
  assert.equal(step.uses, parse(content).jobs.scan.steps[0].uses);
});

test('container images and action references retain digest pinning', async () => {
  for (const [manager, datasource, depName, depType] of [
    ['github-actions', 'github-tags', 'actions/checkout', 'action'],
    ['custom.regex', 'docker', 'nginx', undefined],
    ['dockerfile', 'docker', 'nginx', 'final'],
  ]) {
    assert.equal((await effective(manager, datasource, depName, depType)).pinDigests, true);
  }
});

// Major identity/database migrations require the reviewed sequential upgrade path.
test('identity and PostgreSQL updates remain within rehearsed release series', async () => {
  const identity = await effective('custom.regex', 'docker', 'ghcr.io/goauthentik/server');
  const database = await effective('custom.regex', 'docker', 'postgres');
  const allowed = value => new RegExp(value.slice(1, -1));
  assert.ok(allowed(identity.allowedVersions).test('2026.8.8'));
  assert.ok(!allowed(identity.allowedVersions).test('2026.11.0'));
  assert.ok(allowed(database.allowedVersions).test('18.8-alpine'));
  assert.ok(!allowed(database.allowedVersions).test('19.0-alpine'));
  assert.equal(identity.pinDigests, true);
  assert.equal(database.pinDigests, true);
});
