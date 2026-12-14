#!/usr/bin/python3
"""Offline Authentik/PostgreSQL upgrade; preserve the source database for rollback."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import traceback

SERVICES = {'postgresql', 'authentik-server', 'authentik-worker'}
PERSISTENT = ('media', 'templates', 'certs', 'config')
IMAGE = re.compile(r'^ghcr.io/goauthentik/server:(\d{4}\.\d+\.\d+)(?:@sha256:[a-f0-9]{64})?$')


def run(argv, *, input=None, output=None, timeout=1200):
    result = subprocess.run(argv, input=input, stdout=output or subprocess.PIPE,
                            stderr=subprocess.PIPE, check=True, timeout=timeout)
    return result.stdout


def save(path, value):
    descriptor, name = tempfile.mkstemp(prefix='.upgrade-', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(value, stream, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def release(image):
    match = IMAGE.fullmatch(image)
    if not match:
        raise ValueError('Expected a reviewed Authentik release')
    return tuple(map(int, match[1].split('.')))


def manifest(path):
    value = json.loads(path.read_text())
    expected = [(2025, 10), (2025, 12), (2026, 2), (2026, 5), (2026, 8)]
    if (value.get('schema') != 1 or value.get('postgres_major') != 18
            or [release(image)[:2] for image in value['releases']] != expected
            or any('@sha256:' not in image for image in value['releases'])
            or not re.fullmatch(r'postgres:18\.\d+-alpine@sha256:[a-f0-9]{64}', value['postgres_image'])):
        raise ValueError('Unexpected upgrade release manifest')
    return value


def plan(images, current, postgres_major):
    version = release(current)
    series = [release(image)[:2] for image in images['releases']]
    if version[:2] not in series or not 14 <= postgres_major <= images['postgres_major']:
        raise ValueError('Unsupported source; never downgrade PostgreSQL or skip Authentik releases')
    start = series.index(version[:2])
    if version > release(images['releases'][start]):
        raise ValueError('Source is newer than the reviewed patch; refresh the upgrade manifest')
    return images['releases'][start:]


def copy_owned(source, target):
    source, target = Path(source), Path(target)
    if source.is_dir() and not source.is_symlink():
        shutil.copytree(source, target, symlinks=True, copy_function=copy_owned)
        for directory, _, _ in os.walk(source):
            original = Path(directory)
            metadata = original.stat()
            os.chown(target / original.relative_to(source), metadata.st_uid, metadata.st_gid)
    else:
        shutil.copy2(source, target, follow_symlinks=False)
        metadata = source.lstat()
        os.chown(target, metadata.st_uid, metadata.st_gid, follow_symlinks=False)
    return target


def model(command):
    value = json.loads(run(command + ['config', '--format', 'json']))
    if set(value['services']) != SERVICES:
        raise ValueError('Unexpected services; review outposts and extensions separately')
    return value


def check_deployment(project, data, target_authentik, target_postgres):
    """Run before normal deployment writes Compose, secrets or branding."""
    if (release(target_authentik)[:2] != (2026, 8)
            or not re.fullmatch(r'postgres:18\.\d+-alpine@sha256:[a-f0-9]{64}', target_postgres)):
        raise ValueError('Select the reviewed Authentik series and supported PostgreSQL major')
    if any(path.is_symlink() for path in (project, data, data / 'postgres')):
        raise ValueError('Upgrade paths must not be symlinks')
    if not (project / 'compose.yaml').exists():
        if (data / 'postgres').exists() and any((data / 'postgres').iterdir()):
            raise ValueError('Existing database has no saved Compose model')
        return
    command = ['docker', 'compose', '--project-directory', str(project), '-f', str(project / 'compose.yaml')]
    saved = model(command)
    if (release(saved['services']['authentik-server']['image'])[:2] != release(target_authentik)[:2]
            or saved['services']['postgresql']['image'] != target_postgres
            and (not (data / 'postgres/PG_VERSION').is_file()
                 or int((data / 'postgres/PG_VERSION').read_text().strip()) != 18)):
        raise ValueError('Use the isolated upgrade entry point before changing a release or database major')
    if (data / 'postgres/PG_VERSION').is_file() and (data / 'postgres/PG_VERSION').read_text().strip() != '18':
        raise ValueError('Existing PostgreSQL files require a logical migration')


SNAPSHOT = '''
import hashlib, json
from authentik.core.models import User, Group, Application
from authentik.crypto.models import CertificateKeyPair
from authentik.providers.oauth2.models import OAuth2Provider
def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()
def memberships(user):
    manager = getattr(user, 'groups', None)
    if manager is None or manager.model is not Group:
        manager = user.ak_groups
    return sorted(str(pk) for pk in manager.values_list('pk', flat=True))
def redirects(provider):
    def value(item):
        return getattr(item, 'value', item)
    return sorted([[item.url, value(item.matching_mode),
                    value(getattr(item, 'redirect_uri_type', 'authorization'))]
                   for item in provider.redirect_uris])
value = {
 'users': {str(u.pk): [str(u.uuid), u.username, u.is_active, u.is_superuser, digest(u.password),
     memberships(u),
     sorted(u.get_all_permissions()) if not u.is_superuser else ['superuser']]
     for u in User.objects.all()},
 'groups': {str(g.pk): [g.name, g.is_superuser,
     sorted(str(pk) for pk in g.parents.values_list('pk', flat=True)) if hasattr(g, 'parents')
     else ([str(g.parent_id)] if g.parent_id else [])] for g in Group.objects.all()},
 'applications': {str(a.pk): [a.slug, a.provider_id] for a in Application.objects.all()},
 'providers': {str(p.pk): [p.client_id, digest(p.client_secret), p.sub_mode, p.signing_key_id,
     p.client_type, p.issuer_mode, redirects(p), p.invalidation_flow_id,
     sorted(str(pk) for pk in p.property_mappings.values_list('pk', flat=True))]
     for p in OAuth2Provider.objects.all()},
 'keys': {str(k.pk): [digest(k.certificate_data), digest(k.key_data)]
     for k in CertificateKeyPair.objects.all()
     if k.managed != 'goauthentik.io/crypto/jwt-managed'
     or OAuth2Provider.objects.filter(signing_key=k).exists()},
}
print('UPGRADE_IDENTITY:' + json.dumps(value, default=str, sort_keys=True))
'''


def identity(command):
    output = run(command + ['exec', '-T', 'authentik-server', 'ak', 'shell', '-c', SNAPSHOT])
    lines = [line for line in output.decode().splitlines() if line.startswith('UPGRADE_IDENTITY:')]
    if len(lines) != 1:
        raise ValueError('Identity snapshot was incomplete')
    return json.loads(lines[0].split(':', 1)[1])


# Authentik rotates its internal service JWT certificate on startup. Every OIDC
# signing key (including that key if explicitly assigned) remains checked.
def preserved(before, after):
    for kind, objects in before.items():
        if any(after.get(kind, {}).get(pk) != value for pk, value in objects.items()):
            raise ValueError('Existing identity, role, client or signing-key state changed')


def candidate(source, image, postgres_image, isolated=True):
    value = json.loads(json.dumps(source))
    value['services']['postgresql']['image'] = postgres_image
    value['services']['postgresql'].setdefault('environment', {})['PGDATA'] = '/var/lib/postgresql/data'
    modern = release(image)[:2] >= (2025, 12)
    for service in ('authentik-server', 'authentik-worker'):
        definition = value['services'][service]
        definition['image'] = image
        if isolated:
            definition['networks'] = {'backend': definition.get('networks', {}).get('backend', {})}
        if definition.get('ports'):
            raise ValueError('Authentik must not publish host ports during migration')
        for mount in definition.get('volumes', []):
            if mount['target'] in ('/media', '/data/media'):
                mount['target'] = '/data/media' if modern else '/media'
    if isolated:
        value['networks'] = {'backend': value['networks']['backend']}
    return value


class Upgrade:
    def __init__(self, project, data, images, assets):
        self.project, self.data, self.images, self.assets = project, data, images, assets
        self.command = ['docker', 'compose', '--project-directory', str(project),
                        '-f', str(project / 'compose.yaml')]

    def preflight(self):
        for path in (self.project, self.data, self.data / 'postgres'):
            if path.is_symlink() or not path.is_dir():
                raise ValueError('Expected existing regular project and database directories')
        source = model(self.command)
        if source['services']['authentik-server']['image'] != source['services']['authentik-worker']['image']:
            raise ValueError('Server and worker releases differ')
        actual_authentik = None
        actual_postgres = None
        authentik_ids = set()
        for name in SERVICES:
            container_id = run(self.command + ['ps', '-q', name]).decode().strip()
            if not container_id:
                raise ValueError('All source services must be running')
            info = json.loads(run(['docker', 'inspect', container_id]))[0]
            if (info['Config']['Image'] != source['services'][name]['image']
                    or info['State'].get('Health', {}).get('Status') != 'healthy'):
                raise ValueError('Running release/health differs from saved Compose; recover the source first')
            if name in ('authentik-server', 'authentik-worker'):
                authentik_ids.add(info['Image'])
            if name == 'postgresql':
                metadata = json.loads(run(['docker', 'image', 'inspect', info['Image']]))[0]
                digests = [value for value in metadata.get('RepoDigests', []) if value.startswith('postgres@sha256:')]
                if len(digests) != 1:
                    raise ValueError('Source PostgreSQL requires its immutable upstream image digest')
                actual_postgres = digests[0]
            if name == 'authentik-server':
                metadata = json.loads(run(['docker', 'image', 'inspect', info['Image']]))[0]
                label = (metadata['Config'].get('Labels') or {}).get('org.opencontainers.image.version', '')
                version = re.search(r'(\d{4}\.\d+\.\d+)$', label)
                digests = [value for value in metadata.get('RepoDigests', [])
                           if value.startswith('ghcr.io/goauthentik/server@sha256:')]
                if version is None or not digests:
                    raise ValueError('Source image requires verified upstream version and digest metadata')
                reference = source['services'][name]['image']
                if IMAGE.fullmatch(reference) and release(reference) != tuple(map(int, version[1].split('.'))):
                    raise ValueError('Saved Authentik tag differs from the actual image release')
                actual_authentik = 'ghcr.io/goauthentik/server:' + version[1] + '@' + digests[0].split('@')[1]
        if len(authentik_ids) != 1:
            raise ValueError('Server and worker must use the same immutable source image')
        if (self.data / 'upgrades').is_symlink():
            raise ValueError('Migration receipt storage must not be a symlink')
        for name in ('authentik-server', 'authentik-worker'):
            source['services'][name]['image'] = actual_authentik
        container = run(self.command + ['ps', '-q', 'postgresql']).decode().strip()
        if not container:
            raise ValueError('Source PostgreSQL must be running for a verified logical export')
        details = json.loads(run(['docker', 'inspect', container]))[0]
        pgdata = next((item.split('=', 1)[1] for item in details['Config']['Env']
                       if item.startswith('PGDATA=')), None)
        mounts = [mount for mount in details['Mounts'] if mount['Destination'] == pgdata]
        if (len(mounts) != 1 or mounts[0]['Type'] != 'bind'
                or Path(mounts[0]['Source']).resolve() != self.data / 'postgres'):
            raise ValueError('PGDATA does not use the declared host directory; recover anonymous/other storage first')
        major = int(run(self.command + ['exec', '-T', 'postgresql', 'psql', '-U', 'authentik',
                                       '-d', 'authentik', '-Atc', 'SHOW server_version_num']).strip()) // 10000
        if (self.data / 'postgres/PG_VERSION').read_text().strip() != str(major):
            raise ValueError('Running PostgreSQL disagrees with the saved data directory')
        steps = plan(self.images, source['services']['authentik-server']['image'], major)
        backend = source['networks']['backend']['name']
        if not json.loads(run(['docker', 'network', 'inspect', backend]))[0]['Internal']:
            raise ValueError('Migration requires the existing internal backend network')
        duplicates = run(self.command + ['exec', '-T', 'postgresql', 'psql', '-U', 'authentik',
            '-d', 'authentik', '-Atc', 'SELECT count(*) FROM (SELECT name FROM authentik_core_group '
            'GROUP BY name HAVING count(*) > 1) AS duplicates']).strip()
        if duplicates != b'0':
            raise ValueError('Resolve duplicate group names before the 2025.12 uniqueness migration')
        source['services']['postgresql']['image'] = actual_postgres
        return source, major, steps

    def apply(self, identifier):
        source, major, steps = self.preflight()
        usage = shutil.disk_usage(self.data)
        required = sum(path.stat().st_size for path in self.data.rglob('*')
                       if path.is_file() and not path.is_symlink()
                       and 'upgrades' not in path.relative_to(self.data).parts)
        if usage.free < required * 3 + 1024 ** 3:
            raise ValueError('Insufficient disk space for logical dump, target cluster and rollback files')
        work = self.data / 'upgrades' / identifier
        if work.exists():
            raise ValueError('Never reuse a migration attempt; inspect its receipt or roll it back')
        # Pull the database and current patch before downtime. Subsequent pull
        # failures restore the preserved source; do not require all images on disk.
        for image in [self.images['postgres_image'], steps[0]]:
            run(['docker', 'pull', image])
        work.mkdir(parents=True, mode=0o700)
        work.parent.chmod(0o700)
        state = {'schema': 1, 'phase': 'prepared', 'postgres_source_major': major,
                 'steps': steps, 'completed': [], 'published': False, 'database_moved': False}
        save(work / 'state.json', state)
        copy_owned(self.project / 'compose.yaml', work / 'compose.yaml')
        save(work / 'rollback.compose.json', source)
        try:
            run(self.command + ['stop', 'authentik-worker', 'authentik-server'])
            for name in PERSISTENT:
                copy_owned(self.data / name, work / (name + '.partial'))
                (work / (name + '.partial')).rename(work / name)
            # No app writers remain. Dump with the running source's own pg_dump.
            with (work / 'database.dump').open('xb') as output:
                run(self.command + ['exec', '-T', 'postgresql', 'pg_dump', '-U', 'authentik',
                    '-d', 'authentik', '--format=custom', '--no-owner', '--no-acl'], output=output)
            # Obtain the source identity snapshot on the frozen database with the old image.
            snapshot_model = candidate(source, source['services']['authentik-server']['image'],
                                       source['services']['postgresql']['image'])
            snapshot_model['services']['authentik-server']['networks'] = {'backend': {}}
            save(work / 'source-snapshot.compose.json', snapshot_model)
            snapshot_command = ['docker', 'compose', '--project-directory', str(self.project),
                                '-p', source['name'], '-f', str(work / 'source-snapshot.compose.json')]
            snapshot_output = run(snapshot_command + ['run', '--rm', '--no-deps', '-T',
                'authentik-server', 'shell', '-c', SNAPSHOT])
            lines = [line for line in snapshot_output.decode().splitlines() if line.startswith('UPGRADE_IDENTITY:')]
            if len(lines) != 1:
                raise ValueError('Source identity snapshot was incomplete')
            before = json.loads(lines[0].split(':', 1)[1])
            save(work / 'identity-before.json', before)
            run(self.command + ['stop', 'postgresql'])
            state['phase'] = 'source-stopped'
            save(work / 'state.json', state)
            (self.data / 'postgres').rename(work / 'postgres-original')
            state['database_moved'] = True
            save(work / 'state.json', state)
            (self.data / 'postgres').mkdir(mode=0o700)
            os.chown(self.data / 'postgres', 70, 70)
            save(self.project / 'compose.yaml', candidate(source, steps[0], self.images['postgres_image']))
            run(self.command + ['up', '-d', '--force-recreate', '--wait', '--wait-timeout', '180', 'postgresql'])
            with (work / 'database.dump').open('rb') as stream:
                # stdin is a file, avoiding an in-memory copy of the whole database.
                subprocess.run(self.command + ['exec', '-T', 'postgresql', 'pg_restore', '-U', 'authentik',
                    '-d', 'authentik', '--exit-on-error', '--single-transaction', '--no-owner', '--no-acl'],
                    stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=1800)
            for image in steps:
                run(self.command + ['stop', 'authentik-worker', 'authentik-server'])
                cached = subprocess.run(['docker', 'image', 'inspect', image],
                                        capture_output=True, timeout=30).returncode == 0
                run(['docker', 'pull', image])
                save(self.project / 'compose.yaml', candidate(source, image, self.images['postgres_image']))
                if image == steps[-1]:
                    self.install_assets()
                run(self.command + ['up', '-d', '--force-recreate', '--wait', '--wait-timeout', '900'])
                after = identity(self.command)
                save(work / ('identity-' + '.'.join(map(str, release(image))) + '.json'), after)
                preserved(before, after)
                state.update(phase='migrating', completed=state['completed'] + [image])
                save(work / 'state.json', state)
                print(json.dumps({'phase': 'release-verified', 'release': image}), flush=True)
                if image != steps[-1]:
                    run(self.command + ['stop', 'authentik-worker', 'authentik-server'])
                    run(self.command + ['rm', '-f', 'authentik-worker', 'authentik-server'])
                    if not cached:
                        # Only a newly fetched intermediate image; never prune shared caches.
                        subprocess.run(['docker', 'image', 'rm', image], capture_output=True, timeout=60)
            run(self.command + ['exec', '-T', 'postgresql', 'psql', '-U', 'authentik', '-d',
                                'authentik', '-v', 'ON_ERROR_STOP=1', '-c', 'ANALYZE'])
            # Preserve the original PGDATA. Normal deployment explicitly republishes ingress.
            state.update(phase='verified-isolated', identity_sha256=hashlib.sha256(
                json.dumps(before, sort_keys=True).encode()).hexdigest())
            save(work / 'state.json', state)
            return state
        except Exception as error:
            diagnostic = traceback.format_exc()
            if isinstance(error, subprocess.CalledProcessError):
                diagnostic += '\n' + repr(error.stdout) + '\n' + repr(error.stderr)
            (work / 'diagnostics.log').write_text(diagnostic)
            state['phase'] = 'failed'
            save(work / 'state.json', state)
            self.rollback(work)
            raise

    def install_assets(self):
        directories = ('media', 'templates', 'media/branding', 'media/public', 'media/public/branding',
                       'templates/if', 'templates/branding')
        files = ['templates/if/flow.html', 'templates/branding/welcome-v1.b64', 'media/public/branding/logo-v1.png',
                 *['media/branding/' + name for name in ('login-v2.js', 'login-v3.css', 'logo-v1.png')],
                 *['templates/branding/' + name for name in ('login-v2.js', 'login-v3.css')]]
        if any((self.data / name).is_symlink() for name in (*directories, *files)):
            raise ValueError('Never follow linked identity presentation files during privileged migration')
        owners = {name: (self.data / name).stat() for name in ('media', 'templates')}
        for name in ('media/branding', 'media/public', 'media/public/branding',
                     'templates/if', 'templates/branding'):
            directory = self.data / name
            directory.mkdir(parents=True, exist_ok=True, mode=0o750)
            directory.chmod(0o750)
            owner = owners[name.split('/')[0]]
            os.chown(directory, owner.st_uid, owner.st_gid)
        for name in ('login-v2.js', 'login-v3.css', 'logo-v1.png'):
            destination = self.data / 'media/branding' / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.assets / name, destination)
            destination.chmod(0o640)
            owner = owners['media']
            os.chown(destination, owner.st_uid, owner.st_gid)
            extra = self.data / ('media/public/branding' if name == 'logo-v1.png' else 'templates/branding') / name
            shutil.copyfile(self.assets / name, extra)
            extra.chmod(0o640)
            owner = owners['media' if name == 'logo-v1.png' else 'templates']
            os.chown(extra, owner.st_uid, owner.st_gid)
        target = self.data / 'templates/if/flow.html'
        target.parent.mkdir(parents=True, exist_ok=True)
        marker = re.search(r'{% comment %}(.*?){% endcomment %}',
                           (self.assets / 'flow.html').read_text()).group(1).strip()
        if target.exists() and marker not in target.read_text():
            raise ValueError('Never replace a foreign login template')
        artwork = self.data / 'templates/branding/welcome-v1.b64'
        shutil.copyfile(self.assets / artwork.name, artwork)
        artwork.chmod(0o640)
        os.chown(artwork, owners['templates'].st_uid, owners['templates'].st_gid)
        shutil.copyfile(self.assets / 'flow.html', target)
        target.chmod(0o640)
        owner = owners['templates']
        os.chown(target, owner.st_uid, owner.st_gid)

    def rollback(self, work):
        state = json.loads((work / 'state.json').read_text())
        if state['phase'] == 'rolled-back':
            return
        rollback_model = work / 'rollback.compose.json'
        if not rollback_model.is_file() or rollback_model.is_symlink():
            raise ValueError('Missing immutable rollback model; preserve state for explicit recovery')
        if state['phase'] == 'verified-isolated':
            current = model(self.command)
            if set(current['services']['authentik-server'].get('networks', {})) != {'backend'}:
                raise ValueError('Candidate was republished; use a reviewed recovery point and reconcile later writes')
        run(self.command + ['stop'])
        original = work / 'postgres-original'
        if original.is_dir():
            if (self.data / 'postgres').exists():
                (self.data / 'postgres').rename(work / 'postgres-failed')
            original.rename(self.data / 'postgres')
        for name in PERSISTENT:
            if (work / name).exists():
                failed = work / (name + '-failed')
                if not failed.exists():
                    (self.data / name).rename(failed)
                if not (self.data / name).exists():
                    restored = Path(tempfile.mkdtemp(prefix=name + '-restore-', dir=work)) / name
                    copy_owned(work / name, restored)
                    restored.rename(self.data / name)
        copy_owned(rollback_model, self.project / 'compose.yaml')
        run(self.command + ['up', '-d', '--force-recreate', '--wait', '--wait-timeout', '900'])
        state.update(phase='rolled-back', published=False)
        save(work / 'state.json', state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('check', 'upgrade', 'rollback'))
    parser.add_argument('--environment', choices=('test', 'prod'), required=True)
    parser.add_argument('--releases', type=Path)
    parser.add_argument('--target-image')
    parser.add_argument('--target-postgres')
    parser.add_argument('--assets', type=Path)
    parser.add_argument('--id')
    args = parser.parse_args()
    project = Path('/opt/hou1-authentik') / args.environment
    data = Path('/var/lib/hou1-authentik') / args.environment
    os.umask(0o077)
    if args.action == 'check':
        if not args.target_image or not args.target_postgres:
            parser.error('Select both target images for the deployment guard')
        check_deployment(project, data, args.target_image, args.target_postgres)
        return
    if args.releases is None:
        parser.error('Select the reviewed release manifest')
    images = manifest(args.releases)
    if not args.id or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,47}', args.id):
        parser.error('Select a unique lowercase migration id')
    with (project / '.upgrade.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        upgrade = Upgrade(project, data, images, args.assets)
        if args.action == 'upgrade':
            if args.assets is None:
                parser.error('Select the reviewed branding assets')
            state = upgrade.apply(args.id)
        else:
            upgrade.rollback(data / 'upgrades' / args.id)
            state = json.loads((data / 'upgrades' / args.id / 'state.json').read_text())
        print(json.dumps({'phase': state['phase'], 'published': state['published']}))


if __name__ == '__main__':
    try:
        main()
    except ValueError as error:
        sys.exit(str(error))
    except Exception:
        sys.exit('Upgrade failed; retain the private attempt directory and inspect its state before retrying')
