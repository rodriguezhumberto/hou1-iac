#!/usr/bin/python3
"""Prepare one encrypted recovery point with durable interrupted-writer recovery."""
from contextlib import contextmanager, closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid

CONFIG = Path('/etc/hou1-backup/source.json')
TLS_ACTIVATION = Path('/var/lib/hou1-tls/activation.json')
WRITERS = {'authentik': ['authentik-server', 'authentik-worker'],
           'app': ['astro-app'], 'netbird': ['netbird-server']}
WRITER_READINESS_TIMEOUT = 120
WRITER_INSPECTION_TIMEOUT = 15


def sync_directory(path):
    descriptor = os.open(path, os.O_DIRECTORY)
    try: os.fsync(descriptor)
    finally: os.close(descriptor)


def atomic_json(path, payload):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w') as stream:
        json.dump(payload, stream); stream.flush(); os.fsync(stream.fileno())
    temporary.replace(path)
    sync_directory(path.parent)


def command(argv, *, step, output=None, timeout=300):
    started = time.monotonic()
    try:
        return subprocess.run(argv, stdout=output if output is not None else subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=True, timeout=timeout).stdout
    except subprocess.TimeoutExpired:
        elapsed = time.monotonic() - started
        print(f'HOU1 backup {step} timed out after {elapsed:.1f}s (limit {timeout:.1f}s).', file=sys.stderr)
        raise
    except subprocess.CalledProcessError as error:
        elapsed = time.monotonic() - started
        print(f'HOU1 backup {step} failed after {elapsed:.1f}s (exit code {error.returncode}).', file=sys.stderr)
        raise


def compose(project):
    return ['docker', 'compose', '--project-directory', project['root'], '-p', project['name']]


def wait_writers(project, services):
    """Retain restart intent until every required container is running and healthy."""
    inspect = compose(project) + ['ps', '--all', '--format', 'json']
    deadline = time.monotonic() + WRITER_READINESS_TIMEOUT
    while (remaining := deadline - time.monotonic()) > 0:
        timeout = min(WRITER_INSPECTION_TIMEOUT, remaining)
        try:
            output = command(inspect, step='writer inspection', timeout=timeout).decode()
        except subprocess.TimeoutExpired:
            pass  # A slow inspection can be retried within the readiness window.
        else:
            # Compose releases emit either a JSON array or one object per line.
            containers = json.loads(output) if output.strip().startswith('[') else [
                json.loads(line) for line in output.splitlines() if line.strip()]
            if (isinstance(containers, list) and all(
                    any(item.get('Service') == service for item in containers)
                    and all(item.get('State') == 'running' and item.get('Health', '') in ('', 'healthy')
                            for item in containers if item.get('Service') == service)
                    for service in services)):
                return
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(1, remaining))
    print(f'HOU1 backup writers were not ready after {WRITER_READINESS_TIMEOUT}s.', file=sys.stderr)
    raise RuntimeError('Writer recovery incomplete')


@contextmanager
def frozen(project, services, journal=None):
    base = compose(project)
    running = command(base + ['ps', '--status', 'running', '--services'],
                      step='running writer check').decode().splitlines()
    if not set(services).issubset(running):
        raise RuntimeError('Required writer is not running')
    # Persist before stopping: ExecStopPost/boot recovery must work after SIGKILL.
    if journal is not None:
        path, component = journal
        atomic_json(path, {'schema': 1, 'component': component})
    # Always attempt restart, including a partially failed stop or interrupted snapshot.
    try:
        command(base + ['stop', '--timeout', '30', *services], step='writer shutdown', timeout=90)
        yield
    finally:
        command(base + ['start', *services], step='writer startup', timeout=120)
        wait_writers(project, services)
        if journal is not None:
            path.unlink(); sync_directory(path.parent)


def archive_tree(output, directory, names):
    with tarfile.open(output, 'w:gz', dereference=False) as archive:
        for name in names:
            archive.add(Path(directory) / name, arcname=name)


def copy_media(source, destination):
    """The schema-1 outer archive accepts only directories and regular files."""
    source = Path(source)
    for path in [source, *source.rglob('*')]:
        mode = path.lstat().st_mode
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise ValueError('Unsupported media entry; capture requires regular files and directories')
    shutil.copytree(source, destination, symlinks=True)
    # Recheck the staged tree too: no unsupported entry can enter a promoted point.
    for path in [destination, *destination.rglob('*')]:
        if not (path.is_dir() or path.is_file()) or path.is_symlink():
            raise ValueError('Unsupported staged media entry')


def artifact_module():
    import importlib.util
    helper = Path(__file__).with_name('hou1-application-artifact.py')
    if not helper.exists():
        helper = Path(__file__).resolve().parents[2] / 'application_image/files/artifact.py'
    spec = importlib.util.spec_from_file_location('application_artifact', helper)
    artifact = importlib.util.module_from_spec(spec); spec.loader.exec_module(artifact)
    return artifact


def application_receipt(root, source_root=None):
    return artifact_module().running(root, source_root)


def snapshot_sqlite(database, destination):
    """Read a frozen database and its journals without writing to the source."""
    # SQLite may need a writable shm file even for mode=ro on a WAL database.
    # Rebuild it only in private staging; immutable=1 would ignore committed WAL.
    with tempfile.TemporaryDirectory(prefix='.sqlite-', dir=destination.parent) as directory:
        staged = Path(directory) / database.name
        for suffix in ('', '-wal', '-journal'):
            original = Path(str(database) + suffix)
            if not suffix or original.exists():
                shutil.copyfile(original, Path(str(staged) + suffix))
        with closing(sqlite3.connect(staged)) as source:
            with closing(sqlite3.connect(destination)) as target:
                source.backup(target)
                if (target.execute('PRAGMA integrity_check').fetchall() != [('ok',)]
                        or target.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0] == 0):
                    raise RuntimeError('Invalid SQLite snapshot')


def snapshot(config, work):
    auth, app, netbird = (config[key] for key in ('authentik', 'app', 'netbird'))
    auth_work = work / 'authentik'; auth_work.mkdir()
    intent = Path(config['work_root']) / 'restart-intent.json'
    with frozen(auth, WRITERS['authentik'], (intent, 'authentik')):
        with (auth_work / 'postgresql.sql').open('wb') as sql:
            command(compose(auth) + ['exec', '-T', 'postgresql', 'pg_dump', '-U', 'authentik', '-d',
                                    'authentik', '--no-owner', '--format=plain'],
                    step='Authentik PostgreSQL dump', output=sql)
        archive_tree(auth_work / 'persistent.tar.gz', auth['data'], ['media', 'templates', 'certs', 'config'])
        for name in ('compose.yaml', 'authentik.env', 'oidc-clients.env', 'secrets.enc.yaml'):
            shutil.copyfile(Path(auth['root']) / name, auth_work / name)
    cms = work / 'cms'; (cms / 'database').mkdir(parents=True)
    with frozen(app, WRITERS['app'], (intent, 'app')):
        artifact = artifact_module()
        source_root = str(artifact.source_directory(app['root'], app.get('source_root')))
        application_image = application_receipt(app['root'], source_root)
        database = Path(app['database']) / 'forms.db'
        snapshot_sqlite(database, cms / 'database/forms.db')
        copy_media(app['media'], cms / 'media')
        # Save runtime configuration and TLS, never the live database or plaintext backup directory.
        files = ['.env', 'docker-compose.yml', 'docker-compose.override.yml', 'certbot/conf']
        if application_image is not None:
            files.append('application-image.json')
        care_env = Path(app['root']) / '.care.env'
        if os.path.lexists(care_env):
            info = care_env.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise ValueError('Care environment must be a private regular file')
            files.append('.care.env')
        elif artifact.records_require_care_key(cms / 'database/forms.db'):
            raise ValueError('Private care data requires its recoverable care environment')
        archive_tree(work / 'app-config.tar.gz', app['root'], files)
    # Copy while stopped, then compress after restart. Integrated relays also stop
    # with this container, so preparation runs locally, independently of SSH.
    netbird_copy = work / 'netbird-copy'; netbird_copy.mkdir()
    with frozen(netbird, WRITERS['netbird'], (intent, 'netbird')):
        for name in ['compose.yaml', 'config.yaml', 'dashboard.env', 'secrets.json']:
            shutil.copy2(Path(netbird['root']) / name, netbird_copy / name)
        shutil.copytree(Path(netbird['root']) / 'data', netbird_copy / 'data', symlinks=True)
    try:
        archive_tree(work / 'netbird.tar.gz', netbird_copy, ['compose.yaml', 'config.yaml', 'dashboard.env', 'secrets.json', 'data'])
    finally:
        shutil.rmtree(netbird_copy)
    recovery = work / 'host-recovery'; recovery.mkdir()
    for number, name in enumerate(config['recovery_files']):
        path = Path(name)
        if not path.is_file(): raise ValueError('Missing required host recovery input')
        shutil.copyfile(path, recovery / str(number))
    revision = command(['git', '-C', source_root, 'rev-parse', 'HEAD'], step='source revision check').decode().strip()
    metadata = {'schema': 1, 'environment': config['environment'],
        'staff_revision': revision, 'recovery_files': config['recovery_files'],
        'components': ['authentik', 'netbird', 'cms', 'app-config', 'host-recovery']}
    if application_image is not None:
        if application_image['revision'] != revision:
            raise ValueError('Source revision changed during the backup')
        metadata['application_image'] = application_image
    (work / 'recovery.json').write_text(json.dumps(metadata))


def estimate_bytes(config):
    roots = [config['authentik']['data'], config['app']['database'], config['app']['media'],
             config['netbird']['root'], str(Path(config['app']['root']) / 'certbot/conf')]
    size = 0
    for root in roots:
        for directory, _, files in os.walk(root, followlinks=False):
            for name in files:
                path = Path(directory) / name
                if path.is_file() and not path.is_symlink(): size += path.stat().st_size
    return size


def export(config, stream):
    root = Path(config['work_root']); root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for old in root.glob('.snapshot-*'):
        if old.is_dir() and not old.is_symlink(): shutil.rmtree(old)
    # Reserve three snapshot sizes in addition to the host's operating headroom.
    if shutil.disk_usage(root).free < config['minimum_free_bytes'] + 3 * estimate_bytes(config):
        raise RuntimeError('Insufficient snapshot headroom')
    with tempfile.TemporaryDirectory(prefix='.snapshot-', dir=root) as directory:
        work = Path(directory); payload = work / 'payload'; payload.mkdir()
        snapshot(config, payload)
        # Age encryption is streamed; neither VPS needs an offline recovery identity.
        encrypted = work / 'recovery.age'
        with encrypted.open('wb') as output:
            process = subprocess.Popen(['age', '--encrypt', '--recipient', config['recipient']],
                                       stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL)
            try:
                with tarfile.open(fileobj=process.stdin, mode='w|gz') as archive:
                    for path in sorted(payload.iterdir()): archive.add(path, arcname=path.name)
                process.stdin.close()
                if process.wait(timeout=300) != 0: raise RuntimeError('Encryption failed')
            finally:
                if process.poll() is None: process.kill(); process.wait()
        size = encrypted.stat().st_size
        if not 0 < size <= config['max_archive_bytes']: raise ValueError('Recovery set exceeds budget')
        with encrypted.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        created = int(time.time())
        manifest = dict(schema=1, environment=config['environment'], created=created,
                        id=time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(created))+'-'+uuid.uuid4().hex[:12],
                        size=size, sha256=digest)
        stream.write(json.dumps(manifest).encode() + b'\n')
        with encrypted.open('rb') as archive: shutil.copyfileobj(archive, stream)
        stream.flush()
        return manifest


def status(root, successful, manifest=None):
    path = Path(root) / 'last-export.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    payload = dict(schema=1, last_run_success=int(successful), attempted=int(time.time()),
                   last_success=manifest['created'] if successful else previous.get('last_success', 0))
    atomic_json(path, payload)


def recover(config):
    """Resume only the recorded fixed writer group, then remove partial plaintext."""
    root = Path(config['work_root'])
    intent = root / 'restart-intent.json'
    if intent.exists():
        record = json.loads(intent.read_text())
        component = record.get('component')
        if record != {'schema': 1, 'component': component} or component not in WRITERS:
            raise ValueError('Invalid writer recovery intent')
        # Paths and service arguments come from root-owned config/code, never the journal.
        base = compose(config[component]); services = WRITERS[component]
        command(base + ['start', *services], step='writer recovery startup', timeout=120)
        wait_writers(config[component], services)
        status(root, False)
        intent.unlink(); sync_directory(root)
    for old in root.glob('.snapshot-*'):
        if old.is_dir() and not old.is_symlink(): shutil.rmtree(old)
    for pattern in ('.prepared-*', '*.tmp'):
        for old in root.glob(pattern):
            if old.is_file() and not old.is_symlink(): old.unlink()


def prepare(config):
    """Atomically replace one encrypted recovery point without depending on SSH."""
    root = Path(config['work_root']); root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for old in root.glob('.prepared-*'):
        if old.is_file() and not old.is_symlink(): old.unlink()
    descriptor, name = tempfile.mkstemp(prefix='.prepared-', dir=root)
    staged = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            manifest = export(config, stream)
            stream.flush(); os.fsync(stream.fileno())
        staged.replace(root / 'ready.export')
        directory = os.open(root, os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)
        return manifest
    finally:
        staged.unlink(missing_ok=True)


def run(recovery_only=False):
    import importlib.util
    helper = Path(__file__).with_name('operation_lock.py')
    if not helper.exists():
        helper = Path(__file__).with_name('hou1-backup-operation-lock.py')
    spec = importlib.util.spec_from_file_location('backup_operation_lock', helper)
    operation_lock = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(operation_lock)
    # Recovery retains its immediate failure when another operation owns the lock.
    timeout = 0 if recovery_only else operation_lock.WAIT_SECONDS
    with operation_lock.exclusive(timeout=timeout):
        config = json.loads(CONFIG.read_text())
        recover(config)
        if recovery_only: return
        # A hard kill cannot report failure; record the attempt before stopping writers.
        status(config['work_root'], False)
        try:
            # Renewal shares this lock. A killed receiver releases admission
            # but can leave a torn pair until its durable journal is recovered.
            if TLS_ACTIVATION.exists() or TLS_ACTIVATION.is_symlink():
                raise RuntimeError('Pending TLS activation requires bundle redelivery before capture')
            manifest = prepare(config)
            status(config['work_root'], True, manifest)
        except Exception:
            status(config['work_root'], False)
            raise


def main():
    if os.geteuid() != 0 or sys.argv[1:] not in ([], ['--recover']):
        raise PermissionError('Fixed root preparation or recovery only')
    os.umask(0o077)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: (_ for _ in ()).throw(InterruptedError()))
    run(recovery_only=sys.argv[1:] == ['--recover'])


if __name__ == '__main__':
    try: main()
    except Exception:
        print('HOU1 backup export failed; private diagnostics withheld.', file=sys.stderr)
        sys.exit(1)
