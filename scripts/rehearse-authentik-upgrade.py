#!/usr/bin/env python3
"""Create only disposable identity services; rehearse schema/PG upgrade and rollback."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import traceback
import uuid

from jinja2 import Environment, StrictUndefined
import yaml

ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / 'ansible/playbooks/roles/authentik'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def execute(argv, **kwargs):
    return subprocess.run(argv, check=True, capture_output=True, timeout=1800, **kwargs).stdout


def fixture(output, images):
    project, data = output / 'project', output / 'data'
    project.mkdir(mode=0o700)
    data.mkdir(mode=0o750)
    for name, uid in [('postgres', 70), ('media', 1000), ('templates', 1000),
                      ('certs', 1000), ('config', 1000)]:
        path = data / name
        path.mkdir(mode=0o750)
        os.chown(path, uid, uid)
    project_name = 'identity-upgrade-fixture-' + uuid.uuid4().hex[:10]
    backend = project_name + '-backend'
    for _ in range(64):
        octet = secrets.randbelow(240) + 8
        subnet = f'10.254.{octet}.0/24'
        try:
            execute(['docker', 'network', 'create', '--internal', '--subnet', subnet, backend])
            break
        except subprocess.CalledProcessError:
            continue
    else:
        raise ValueError('No disposable backend subnet was available')
    address = f'10.254.{octet}.3'
    values = yaml.safe_load((ROLE / 'defaults/main.yml').read_text())
    values.update(authentik_compose_project=project_name, authentik_environment='test',
                  authentik_data_root=str(data), authentik_ingress_network=backend,
                  authentik_image=images['releases'][0],
                  authentik_postgres_image='postgres:16.16-alpine@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d')
    rendered = Environment(undefined=StrictUndefined).from_string(
        (ROLE / 'templates/compose.yaml.j2').read_text()).render(**values)
    model = yaml.safe_load(rendered)
    model['networks'] = {'backend': {'external': True, 'name': backend}}
    for name in ('authentik-server', 'authentik-worker'):
        model['services'][name]['networks'] = {'backend': {'ipv4_address': address} if name == 'authentik-server' else {}}
        for mount in model['services'][name]['volumes']:
            if mount.endswith(':/data/media'):
                model['services'][name]['volumes'][model['services'][name]['volumes'].index(mount)] = mount.replace(':/data/media', ':/media')
    (project / 'compose.yaml').write_text(json.dumps(model))
    env = {'AUTHENTIK_SECRET_KEY': secrets.token_hex(32),
           'AUTHENTIK_POSTGRESQL__HOST': 'postgresql', 'AUTHENTIK_POSTGRESQL__NAME': 'authentik',
           'AUTHENTIK_POSTGRESQL__USER': 'authentik', 'AUTHENTIK_POSTGRESQL__PASSWORD': secrets.token_hex(32),
           'AUTHENTIK_DISABLE_UPDATE_CHECK': 'true', 'AUTHENTIK_ERROR_REPORTING__ENABLED': 'false',
           'AUTHENTIK_BOOTSTRAP_TOKEN': secrets.token_hex(32),
           'AUTHENTIK_BOOTSTRAP_PASSWORD': secrets.token_hex(20)}
    env['POSTGRES_PASSWORD'] = env['AUTHENTIK_POSTGRESQL__PASSWORD']
    (project / 'authentik.env').write_text(''.join(key + '=' + value + '\n' for key, value in env.items()))
    (project / 'fixture.json').write_text(json.dumps({'kind': 'isolated-authentik-upgrade-fixture-v1',
                                                    'origin': 'http://' + address + ':9000'}))
    return project, data, backend, env


def seed(project, env):
    sys.path.insert(0, str(ROOT / 'tests'))
    from identity_fixtures import identity_manifest
    bootstrap = load('upgrade_fixture_bootstrap', ROLE / 'files/bootstrap.py')
    path = project / 'fixture.json'
    value = json.loads(path.read_text())
    class SourceAPI(bootstrap.AuthentikAPI):
        def request(self, method, path, payload=None):
            if payload and 'redirect_uris' in payload:
                payload = {**payload, 'redirect_uris': [
                    {key: val for key, val in item.items() if key != 'redirect_uri_type'}
                    for item in payload['redirect_uris'] if item.get('redirect_uri_type') != 'logout']}
            return super().request(method, path, payload)
    api = SourceAPI(value['origin'], env['AUTHENTIK_BOOTSTRAP_TOKEN'])
    manifest = identity_manifest()
    # The source uses the original group interface; normal bootstrap switches it
    # to user.groups only after the migration has reached the new release.
    for mapping in manifest['scope_mappings']:
        mapping['expression'] = mapping['expression'].replace('user.groups', 'user.ak_groups')
    manifest['users'] = [{'username': 'migration-reader', 'email': 'reader@example.invalid',
                          'groups': [manifest['groups'][0]['name']]}]
    client_secrets = {name: secrets.token_hex(32) for name in ('STAFF_OIDC_CLIENT_SECRET', 'NETBIRD_OIDC_CLIENT_SECRET')}
    bootstrap.apply(manifest, api, client_secrets)
    user = api.find('core/users', 'username', 'migration-reader')
    password = secrets.token_hex(20)
    api.request('POST', f"/core/users/{user['pk']}/set_password/", {'password': password})
    value.update(password=password, user_pk=user['pk'], manifest=manifest, client_secrets=client_secrets)
    path.write_text(json.dumps(value))


def enable_branding(project):
    bootstrap = load('upgrade_fixture_branding', ROLE / 'files/bootstrap.py')
    path = project / 'fixture.json'
    value = json.loads(path.read_text())
    env = dict(line.split('=', 1) for line in (project / 'authentik.env').read_text().splitlines())
    class IsolatedSourceAPI(bootstrap.AuthentikAPI):
        def request(self, method, path, payload=None):
            if payload and payload.get('provider_type') == 'google':
                issuer = value['origin'] + '/application/o/' + value['manifest']['staff']['application_slug'] + '/'
                payload = {**payload, 'oidc_well_known_url': issuer + '.well-known/openid-configuration',
                           'oidc_jwks_url': issuer + 'jwks/'}
            return super().request(method, path, payload)
    api = IsolatedSourceAPI(value['origin'], env['AUTHENTIK_BOOTSTRAP_TOKEN'])
    # The existing synthetic issuer supplies discovery/JWKS inside the isolated
    # network. No request goes to Google. Only the source's native control is exercised;
    # the browser completes login through the local administrator fallback.
    bootstrap.apply_google({'client_id': 'fixture.apps.googleusercontent.com',
                            'allowed_emails': ['allowed@example.invalid']}, api, secrets.token_hex(32))
    brand = api.find('core/brands', 'default', True)
    attributes = brand['attributes']
    marker = re.search(r'brand\.attributes\.([A-Za-z_]+)',
                       (ROLE / 'files/branding/flow.html').read_text())[1]
    attributes[marker] = {'environment': 'test'}
    api.request('PATCH', f"/core/brands/{brand['brand_uuid']}/", {
        'attributes': attributes,
        'branding_custom_css': (ROLE / 'files/branding/login-v3.css').read_text(),
        'branding_logo': 'branding/logo-v1.png', 'branding_favicon': 'branding/logo-v1.png'})
    value['branding'] = True
    path.write_text(json.dumps(value))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Run as root for disposable bind-directory ownership; never supply private runtime paths')
    output = args.output.absolute()
    if output.exists():
        parser.error('Choose a new output directory; prior attempts must remain separate')
    os.umask(0o077)
    output.mkdir(mode=0o700, parents=True)
    upgrade = load('identity_upgrade_fixture', ROLE / 'files/upgrade.py')
    images = upgrade.manifest(ROLE / 'files/upgrade-releases.json')
    project, data, backend, env = fixture(output, images)
    command = ['docker', 'compose', '--project-directory', str(project), '-f', str(project / 'compose.yaml')]
    actor = upgrade.Upgrade(project, data, images, ROLE / 'files/branding')
    summary = {'schema': 1, 'scope': 'disposable-synthetic-services', 'published_ports': 0,
               'external_network': False, 'status': 'running'}
    try:
        execute(command + ['up', '-d', '--wait', '--wait-timeout', '900'])
        seed(project, env)
        browser = ['node', str(ROOT / 'tests/authentik_upgrade_browser.cjs'), str(project / 'fixture.json')]
        execute(browser + [str(output / 'oidc-before.json')], cwd=ROOT)
        summary['upgrade'] = actor.apply('rehearsal-01')
        enable_branding(project)
        execute(command + ['restart', 'postgresql'])
        execute(command + ['up', '-d', '--wait', '--wait-timeout', '900'])
        after = output / 'oidc-after.json'
        execute(browser + [str(after)], cwd=ROOT)
        if json.loads((output / 'oidc-before.json').read_text()) != json.loads(after.read_text()):
            raise ValueError('OIDC subjects, role claims, issuer, audience or signing keys changed')
        summary['postgres_restart_persistence'] = True
        actor.rollback(data / 'upgrades/rehearsal-01')
        fixture_value = json.loads((project / 'fixture.json').read_text())
        fixture_value['branding'] = False
        (project / 'fixture.json').write_text(json.dumps(fixture_value))
        rollback = output / 'oidc-rollback.json'
        execute(browser + [str(rollback)], cwd=ROOT)
        if json.loads((output / 'oidc-before.json').read_text()) != json.loads(rollback.read_text()):
            raise ValueError('Cold rollback changed the verified OIDC contract')
        summary.update(status='complete', cold_rollback=True)
    except Exception as error:
        summary['status'] = 'failed'
        diagnostics = traceback.format_exc()
        if isinstance(error, subprocess.CalledProcessError):
            diagnostics += '\n' + repr(error.stdout) + '\n' + repr(error.stderr)
        (output / 'diagnostics.log').write_text(diagnostics)
        raise
    finally:
        upgrade.save(output / 'summary.json', summary)
        execute(command + ['down', '--remove-orphans', '--volumes', '--timeout', '10'])
        execute(['docker', 'network', 'rm', backend])
    print('Disposable Authentik/PostgreSQL upgrade, restart persistence and cold rollback passed')


if __name__ == '__main__':
    main()
