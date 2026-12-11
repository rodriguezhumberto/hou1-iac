"""Consistent snapshots, offline age recovery, restart safety and narrow transport policies."""
from contextlib import closing, redirect_stderr
import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


source=load('backup_export',ROOT/'ansible/playbooks/roles/backup_source/files/export.py')
reader=load('backup_reader',ROOT/'ansible/playbooks/roles/backup_source/files/serve.py')
gateway=load('backup_gateway',ROOT/'ansible/playbooks/roles/backup_source/files/gateway.py')
recovery=load('backup_recovery',ROOT/'scripts/verify-recovery.py')
policies=load('backup_policies',ROOT/'ansible/playbooks/filter_plugins/netbird_policies.py')


def writer_status(services=None):
    return json.dumps([dict(Service=service, State='running', Health='healthy')
                       for service in (services or [item for group in source.WRITERS.values() for item in group])]).encode()


class BackupProtocolTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('age'),'age required')
    def test_digest_receipt_survives_encrypted_capture_and_offline_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); config, key = self.fixture(root)
            revision = 'a' * 40
            receipt = dict(schema=1, image='ghcr.io/rodriguezhumberto/pearland-paws/app@sha256:' + 'b' * 64,
                           revision=revision, platform='linux/amd64', image_id='sha256:' + 'c' * 64)
            (Path(config['app']['root']) / 'application-image.json').write_text(json.dumps(receipt))
            care_env = Path(config['app']['root']) / '.care.env'
            care_env.write_text('CARE_DATA_KEY_ID=fixture\n')
            care_env.chmod(0o600)

            def command(argv, *, step, output=None, timeout=300):
                if '--format' in argv: return writer_status()
                if 'ps' in argv: return b'authentik-server\nauthentik-worker\nastro-app\nnetbird-server\n'
                if 'pg_dump' in argv: output.write(b'CREATE TABLE restored (value text);'); return b''
                if argv[0] == 'git': return revision.encode()
                return b''
            stream = io.BytesIO()
            with patch.object(source, 'command', side_effect=command), patch.object(source, 'application_receipt', return_value=receipt):
                source.export(config, stream)
            stream.seek(0)
            manifest = root / 'manifest.json'; manifest.write_bytes(stream.readline())
            archive = root / 'recovery.age'; archive.write_bytes(stream.read())
            output = root / 'extracted'
            recovery.verify(archive, manifest, key, output, 'test')
            self.assertEqual(json.loads((output / 'recovery.json').read_text())['application_image'], receipt)
            self.assertEqual(json.loads((output / 'app-config/application-image.json').read_text()), receipt)
            self.assertEqual((output / 'app-config/.care.env').read_text(), care_env.read_text())


    def fixture(self,root):
        app,auth,data,netbird=[root/p for p in ['app','auth','authdata','netbird']]
        for p in [app/'database',app/'media',auth,data/'media',data/'templates',data/'certs',data/'config',netbird/'data']:p.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(app/'database/forms.db')) as db, db:
            db.executescript('CREATE TABLE fixture (value text); INSERT INTO fixture VALUES ("recover-me");')
        (app/'media/photo.jpg').write_bytes(b'fixture-media')
        for p,names in [(auth,['compose.yaml','authentik.env','oidc-clients.env','secrets.enc.yaml']),(app,['.env','docker-compose.yml','docker-compose.override.yml']),(netbird,['compose.yaml','config.yaml','dashboard.env','secrets.json'])]:
            for name in names:(p/name).write_text('synthetic-private-config')
        keys = dict(relay_auth_secret=base64.b64encode(b'r' * 32).decode(),
                    store_encryption_key=base64.b64encode(b's' * 32).decode(),
                    cookie_encryption_key=base64.b64encode(b'c' * 32).decode())
        (netbird/'secrets.json').write_text(json.dumps(keys))
        (netbird/'config.yaml').write_text(json.dumps({'server': {
            'authSecret': keys['relay_auth_secret'],
            'store': {'encryptionKey': keys['store_encryption_key']},
            'auth': {'sessionCookieEncryptionKey': keys['cookie_encryption_key']}}}))
        (app/'certbot/conf').mkdir(parents=True)
        (app/'certbot/conf/cert.pem').write_text('synthetic-certificate')
        # Certbot's relative renewal symlinks must survive safe offline extraction.
        (app/'certbot/conf/link.pem').symlink_to('cert.pem')
        (netbird/'data/state.db').write_bytes(b'netbird-fixture-state')
        identity=root/'offline.agekey'
        subprocess.run(['age-keygen','-o',str(identity)],check=True,capture_output=True)
        recipient=subprocess.run(['age-keygen','-y',str(identity)],check=True,capture_output=True,text=True).stdout.strip()
        hostkey=root/'host.agekey';hostkey.write_text('synthetic-host-runtime-key')
        return dict(environment='test',recipient=recipient,work_root=str(root/'work'),minimum_free_bytes=0,max_archive_bytes=10000000,
            authentik=dict(root=str(auth),data=str(data),name='auth-test'),app=dict(root=str(app),name='app-test',database=str(app/'database'),media=str(app/'media')),
            netbird=dict(root=str(netbird),name='netbird-test'),recovery_files=[str(hostkey)]),identity

    @unittest.skipUnless(shutil.which('age'),'age required')
    def test_snapshot_offline_encrypt_decrypt_and_sqlite_media_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);config,key=self.fixture(root);events=[]
            def command(argv, *, step, output=None, timeout=300):
                events.append(argv)
                if '--format' in argv: return writer_status()
                if argv[-4:]==['ps','--status','running','--services']:
                    return b'authentik-server\nauthentik-worker\nastro-app\nnetbird-server\n'
                if 'pg_dump' in argv:output.write(b'CREATE TABLE recovered (value text);\n');return b''
                if argv[0]=='git':return b'0123456789012345678901234567890123456789\n'
                return b''
            stream=io.BytesIO()
            archive_tree=source.archive_tree
            def archive_after_restart(output,directory,names):
                if Path(output).name=='netbird.tar.gz':
                    self.assertIn(['start','netbird-server'], [event[-2:] for event in events])
                    self.assertEqual(events[-1][-4:], ['ps', '--all', '--format', 'json'])
                return archive_tree(output,directory,names)
            with patch.object(source,'command',side_effect=command),patch.object(source,'archive_tree',side_effect=archive_after_restart),patch.object(source,'application_receipt',return_value=None):
                source.prepare(config)
            reader.serve(config,stream)
            stream.seek(0);manifest=json.loads(stream.readline());archive=root/'recovery.age';archive.write_bytes(stream.read())
            self.assertNotIn(b'synthetic-private-config',archive.read_bytes())
            metadata=root/'manifest.json';metadata.write_text(json.dumps(manifest));output=root/'restore'
            report=recovery.verify(archive,metadata,key,output,'test')
            self.assertTrue(report['offline_decryption'])
            with sqlite3.connect(output/'cms/database/forms.db') as db:
                self.assertEqual(db.execute('SELECT value FROM fixture').fetchone(),('recover-me',))
            self.assertEqual((output/'cms/media/photo.jpg').read_bytes(),b'fixture-media')
            self.assertTrue((output/'app-config/certbot/conf/link.pem').is_symlink())
            self.assertEqual((output/'netbird-files/data/state.db').read_bytes(),b'netbird-fixture-state')
            self.assertEqual((output/'netbird-files/secrets.json').read_bytes(),
                             (Path(config['netbird']['root'])/'secrets.json').read_bytes())
            prepare = load('backup_host_prepare', ROOT/'ansible/playbooks/roles/host_recovery/files/prepare.py')
            restore = load('backup_host_restore', ROOT/'ansible/playbooks/roles/host_recovery/files/restore.py')
            saved = output/'netbird-files'
            values = prepare.netbird_secrets(json.loads((saved/'config.yaml').read_text()), saved)
            secret_file = root/'validated-secrets.json'; secret_file.write_text(json.dumps(values))
            with patch.object(restore.os, 'chown'):
                restore.copy_netbird(saved, root/'guest-netbird', secret_file)
            self.assertEqual(prepare.netbird_secrets(
                json.loads((root/'guest-netbird/config.yaml').read_text()), root/'guest-netbird'), values)
            self.assertEqual((root/'guest-netbird/secrets.json').stat().st_mode & 0o777, 0o600)
            self.assertEqual((output/'host-recovery/0').read_text(),'synthetic-host-runtime-key')
            stops=[e for e in events if 'stop' in e];starts=[e for e in events if 'start' in e]
            self.assertEqual(len(stops),3);self.assertEqual(len(starts),3)
            self.assertEqual([p.name for p in (root/'work').iterdir()],['ready.export'])
            for env,changes in [('production',{}),('test',{'size':manifest['size']+1}),('test',{'sha256':'0'*64})]:
                metadata.write_text(json.dumps({**manifest,**changes}))
                with self.assertRaises(ValueError):recovery.verify(archive,metadata,key,root/'failed',env)

    @unittest.skipUnless(shutil.which('age'), 'age required')
    def test_snapshot_includes_committed_wal_from_read_only_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config, key = self.fixture(root)
            database = Path(config['app']['database']) / 'forms.db'
            # A stopped WAL writer can leave committed rows outside the main file.
            # The service sandbox permits reading these files, but no shm creation.
            with closing(sqlite3.connect(root / 'live.db')) as live:
                live.execute('PRAGMA journal_mode=WAL')
                live.execute('PRAGMA wal_autocheckpoint=0')
                live.execute('CREATE TABLE fixture (value text)')
                live.execute("INSERT INTO fixture VALUES ('committed-in-wal')")
                live.commit()
                for suffix in ('', '-wal'):
                    shutil.copyfile(root / ('live.db' + suffix), Path(str(database) + suffix))
            originals = {p.name: p.read_bytes() for p in database.parent.iterdir()}
            for path in database.parent.iterdir():
                path.chmod(0o400)
            database.parent.chmod(0o500)
            def command(argv, *, step, output=None, timeout=300):
                if '--format' in argv: return writer_status()
                if 'ps' in argv:
                    return b'authentik-server\nauthentik-worker\nastro-app\nnetbird-server\n'
                if 'pg_dump' in argv:
                    output.write(b'CREATE TABLE restored (value text);')
                if argv[0] == 'git':
                    return b'a' * 40
                return b''
            try:
                with patch.object(source, 'command', side_effect=command), \
                        patch.object(source, 'application_receipt', return_value=None):
                    source.prepare(config)
                stream = io.BytesIO()
                reader.serve(config, stream)
                stream.seek(0)
                manifest = root / 'manifest.json'
                manifest.write_bytes(stream.readline())
                archive = root / 'recovery.age'
                archive.write_bytes(stream.read())
                recovery.verify(archive, manifest, key, root / 'restored', 'test')
                with closing(sqlite3.connect(root / 'restored/cms/database/forms.db')) as restored:
                    self.assertEqual(restored.execute('SELECT value FROM fixture').fetchall(),
                                     [('committed-in-wal',)])
                self.assertEqual({p.name: p.read_bytes() for p in database.parent.iterdir()}, originals)
                self.assertFalse(list((root / 'work').glob('.snapshot-*')))
            finally:
                database.parent.chmod(0o700)

    def test_media_rejects_links_and_special_entries_before_point_promotion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media = root / 'media'; media.mkdir()
            (media / 'photo').write_bytes(b'synthetic media')
            for kind in ('relative', 'escaping', 'fifo'):
                with self.subTest(kind=kind):
                    entry = media / 'unsupported'
                    if kind == 'fifo': os.mkfifo(entry)
                    else: entry.symlink_to('photo' if kind == 'relative' else '../outside')
                    ready = root / 'ready.export'; ready.write_bytes(b'previous point')
                    def capture(config, stream):
                        source.copy_media(media, root / 'staged')
                    with patch.object(source, 'export', side_effect=capture):
                        with self.assertRaisesRegex(ValueError, 'Unsupported media'):
                            source.prepare({'work_root': str(root)})
                    self.assertEqual(ready.read_bytes(), b'previous point')
                    self.assertFalse((root / 'staged').exists())
                    entry.unlink()
            source.copy_media(media, root / 'staged')
            self.assertEqual((root / 'staged/photo').read_bytes(), b'synthetic media')

    def test_restart_waits_for_health_and_keeps_intent_when_writer_exits(self):
        project = {'name': 'fixture', 'root': '/fixture'}
        with tempfile.TemporaryDirectory() as directory:
            intent = Path(directory) / 'restart-intent.json'
            states = [dict(Service='astro-app', State='running', Health='starting'),
                      dict(Service='astro-app', State='exited', Health='')]
            def command(argv, **kwargs):
                if '--services' in argv: return b'astro-app\n'
                if '--format' in argv: return json.dumps([states.pop(0)]).encode()
                return b''
            with patch.object(source, 'command', side_effect=command), \
                    patch.object(source.time, 'monotonic', side_effect=[0, 1, 2, 121]), \
                    patch.object(source.time, 'sleep'):
                with self.assertRaisesRegex(RuntimeError, 'Writer recovery incomplete'):
                    with source.frozen(project, ['astro-app'], (intent, 'app')): pass
            self.assertTrue(intent.exists())
            ready = json.dumps([dict(Service='astro-app', State='running', Health='healthy')]).encode()
            with patch.object(source, 'command', side_effect=[b'', ready]):
                source.recover({'work_root': directory, 'app': project})
            self.assertFalse(intent.exists())

    def test_writer_health_poll_accepts_compose_ndjson_and_absent_healthchecks(self):
        project = {'name': 'fixture', 'root': '/fixture'}
        states = [dict(Service='astro-app', State='running', Health='starting'),
                  dict(Service='astro-app', State='running', Health='healthy')]
        def poll(argv, **kwargs):
            return json.dumps(states.pop(0)).encode() + b'\n'
        with patch.object(source, 'command', side_effect=poll), patch.object(source.time, 'sleep') as sleep:
            source.wait_writers(project, ['astro-app'])
            sleep.assert_called_once_with(1)
        with patch.object(source, 'command', return_value=b'{"Service":"netbird-server","State":"running","Health":""}\n'):
            source.wait_writers(project, ['netbird-server'])

    def test_writer_inspection_timeout_retries_until_healthy_without_logging_command_details(self):
        project = {'name': 'fixture', 'root': '/fixture'}
        starting = b'{"Service":"astro-app","State":"running","Health":"starting"}\n'
        results = [subprocess.TimeoutExpired(['private command argument'], 15, stderr=b'private stderr'),
                   subprocess.CompletedProcess([], 0, stdout=starting),
                   subprocess.CompletedProcess([], 0, stdout=writer_status(['astro-app']))]
        log = io.StringIO()
        with patch.object(source.subprocess, 'run', side_effect=results) as run, \
                patch.object(source.time, 'sleep') as sleep, redirect_stderr(log):
            source.wait_writers(project, ['astro-app'])
        self.assertEqual(run.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertRegex(log.getvalue(), r'writer inspection timed out after \d+\.\ds \(limit 15\.0s\)')
        self.assertNotIn('private', log.getvalue())

    def test_writer_inspection_cannot_exceed_the_remaining_readiness_window(self):
        project = {'name': 'fixture', 'root': '/fixture'}
        timeout = subprocess.TimeoutExpired(['docker', 'compose', 'ps'], 6)
        log = io.StringIO()
        with patch.object(source, 'command', side_effect=timeout) as run, \
                patch.object(source.time, 'monotonic', side_effect=[0, 114, 120, 120]), \
                patch.object(source.time, 'sleep') as sleep, redirect_stderr(log):
            with self.assertRaisesRegex(RuntimeError, 'Writer recovery incomplete'):
                source.wait_writers(project, ['astro-app'])
        run.assert_called_once_with(source.compose(project) + ['ps', '--all', '--format', 'json'],
                                    step='writer inspection', timeout=6)
        sleep.assert_not_called()
        self.assertIn('writers were not ready after 120s', log.getvalue())

    def test_writer_inspection_reports_nonzero_exit_and_fails_immediately(self):
        project = {'name': 'fixture', 'root': '/fixture'}
        error = subprocess.CalledProcessError(3, ['private command argument'], stderr=b'private stderr')
        log = io.StringIO()
        with patch.object(source.subprocess, 'run', side_effect=error) as run, redirect_stderr(log):
            with self.assertRaises(subprocess.CalledProcessError):
                source.wait_writers(project, ['astro-app'])
        self.assertEqual(run.call_count, 1)
        self.assertRegex(log.getvalue(), r'writer inspection failed after \d+\.\ds \(exit code 3\)')
        self.assertNotIn('private', log.getvalue())

    def test_failed_preparation_preserves_previous_completed_ciphertext(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);ready=root/'ready.export';ready.write_bytes(b'previous-complete-point')
            def fail(config,stream):
                stream.write(b'partial-new-point');raise RuntimeError('Interrupted local preparation')
            with patch.object(source,'export',side_effect=fail):
                with self.assertRaises(RuntimeError):source.prepare({'work_root':str(root)})
            self.assertEqual(ready.read_bytes(),b'previous-complete-point')
            self.assertEqual(list(root.iterdir()),[ready])

    def test_reader_rejects_stale_corrupt_partial_wrong_environment_and_symlink_before_streaming(self):
        import hashlib
        payload=b'age-encryption.org/v1\nfixture-only-ciphertext';now=1800000000
        manifest=dict(schema=1,environment='test',id='20270115T080000Z-abcdef123456',created=now,
                      size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);config=dict(work_root=str(root),environment='test',max_archive_bytes=10000)
            for changes,body in [({'created':now-21601},payload),({'created':now+61},payload),
                                 ({'environment':'production'},payload),({'sha256':'0'*64},payload),
                                 ({},payload[:-1]),({},payload+b'extra')]:
                (root/'ready.export').write_bytes(json.dumps({**manifest,**changes}).encode()+b'\n'+body)
                output=io.BytesIO()
                with self.assertRaises(ValueError):reader.serve(config,output,now=now)
                self.assertEqual(output.getvalue(),b'')
            (root/'outside').write_bytes(json.dumps(manifest).encode()+b'\n'+payload)
            (root/'ready.export').unlink();(root/'ready.export').symlink_to(root/'outside')
            with self.assertRaises(OSError):reader.serve(config,io.BytesIO(),now=now)

    @unittest.skipUnless(shutil.which('docker') and shutil.which('age'),'Docker/age required')
    def test_real_postgresql_clean_import_from_encrypted_recovery(self):
        import time, uuid
        if subprocess.run(['docker','info'],capture_output=True).returncode: self.skipTest('Docker daemon unavailable')
        name='hou1-pg-backup-fixture-'+uuid.uuid4().hex[:10]
        subprocess.run(['docker','run','-d','--rm','--name',name,'--network','none','--tmpfs','/var/lib/postgresql/data:rw,size=256m','-e','POSTGRES_HOST_AUTH_METHOD=trust','-e','POSTGRES_USER=authentik','-e','POSTGRES_DB=authentik','postgres:16.6-alpine'],check=True,capture_output=True)
        try:
            for _ in range(100):
                if subprocess.run(['docker','exec',name,'pg_isready','-h','127.0.0.1','-U','authentik'],capture_output=True).returncode==0:break
                time.sleep(.1)
            subprocess.run(['docker','exec',name,'psql','-U','authentik','-d','authentik','-c',"CREATE TABLE backup_fixture (value text); INSERT INTO backup_fixture VALUES ('recover-real-postgres');"],check=True,capture_output=True)
            with tempfile.TemporaryDirectory() as folder:
                root=Path(folder);config,key=self.fixture(root)
                def command(argv, *, step, output=None, timeout=300):
                    if 'pg_dump' in argv:
                        return subprocess.run(['docker','exec',name,'pg_dump','-U','authentik','-d','authentik','--no-owner','--format=plain'],stdout=output,stderr=subprocess.PIPE,check=True).stdout
                    if '--format' in argv: return writer_status()
                    if 'ps' in argv:return b'authentik-server\nauthentik-worker\nastro-app\nnetbird-server\n'
                    if argv[0]=='git':return b'0123456789012345678901234567890123456789'
                    return b''
                output=io.BytesIO()
                with patch.object(source,'command',side_effect=command),patch.object(source,'application_receipt',return_value=None):source.export(config,output)
                output.seek(0);manifest=root/'manifest.json';manifest.write_bytes(output.readline());archive=root/'recovery.age';archive.write_bytes(output.read())
                recovery.verify(archive,manifest,key,root/'restored','test')
                subprocess.run(['docker','exec',name,'createdb','-U','authentik','recovered'],check=True,capture_output=True)
                sql=(root/'restored/authentik/postgresql.sql').read_bytes()
                subprocess.run(['docker','exec','-i',name,'psql','-v','ON_ERROR_STOP=1','-U','authentik','-d','recovered'],input=sql,check=True,capture_output=True)
                row=subprocess.run(['docker','exec',name,'psql','-XqAt','-U','authentik','-d','recovered','-c','SELECT value FROM backup_fixture'],check=True,capture_output=True,text=True).stdout.strip()
                self.assertEqual(row,'recover-real-postgres')
        finally:subprocess.run(['docker','rm','-f',name],capture_output=True)

    def test_snapshot_failure_and_partial_stop_restart_writers(self):
        project={'name':'fixture','root':'/fixture'}
        events=[]
        def command(argv,**kwargs):
            events.append(argv)
            if '--format' in argv: return writer_status()
            if 'ps' in argv:return b'astro-app\n'
            if 'stop' in argv:raise RuntimeError('Synthetic failed stop')
        with patch.object(source,'command',side_effect=command):
            with self.assertRaises(RuntimeError):
                with source.frozen(project,['astro-app']):pass
        self.assertIn(['start','astro-app'], [event[-2:] for event in events])
        with patch.object(source,'command',side_effect=lambda argv,**_:writer_status() if '--format' in argv else b'astro-app\n') as run:
            with self.assertRaises(ValueError):
                with source.frozen(project,['astro-app']):raise ValueError('snapshot failed')
        self.assertEqual(run.call_args.args[0][-4:], ['ps', '--all', '--format', 'json'])

    def test_durable_intent_precedes_stop_and_survives_failed_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);intent=root/'restart-intent.json';events=[]
            project={'name':'fixture','root':'/fixture'}
            def command(argv,**kwargs):
                events.append(argv)
                if '--format' in argv: return writer_status()
                if 'ps' in argv:return b'astro-app\n'
                if 'stop' in argv:self.assertEqual(json.loads(intent.read_text()),dict(schema=1,component='app'))
                if 'start' in argv:raise RuntimeError('Synthetic restart failure')
            with patch.object(source,'command',side_effect=command):
                with self.assertRaises(RuntimeError):
                    with source.frozen(project,['astro-app'],(intent,'app')):pass
            self.assertTrue(intent.exists())

    def test_recovery_restarts_only_recorded_writers_cleans_partials_and_preserves_complete_point(self):
        for component,services in source.WRITERS.items():
            with self.subTest(component=component),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);config=dict(work_root=str(root),**{name:dict(name=name+'-fixture',root='/fixture/'+name) for name in source.WRITERS})
                (root/'restart-intent.json').write_text(json.dumps(dict(schema=1,component=component)))
                (root/'last-export.json').write_text(json.dumps(dict(last_success=1234)))
                (root/'ready.export').write_bytes(b'previous-complete-point')
                (root/'.snapshot-fixture').mkdir();(root/'.snapshot-fixture/private').write_bytes(b'partial-plaintext')
                (root/'.prepared-fixture').write_bytes(b'partial-ciphertext')
                with patch.object(source,'command',side_effect=[b'', writer_status(services)]) as run:
                    source.recover(config)
                self.assertEqual(run.call_args_list[0].args[0],source.compose(config[component])+['start',*services])
                self.assertEqual((root/'ready.export').read_bytes(),b'previous-complete-point')
                self.assertEqual(json.loads((root/'last-export.json').read_text())['last_success'],1234)
                self.assertEqual(json.loads((root/'last-export.json').read_text())['last_run_success'],0)
                self.assertFalse((root/'restart-intent.json').exists())
                self.assertFalse(list(root.glob('.snapshot-*')));self.assertFalse(list(root.glob('.prepared-*')))

    def test_invalid_or_failed_recovery_keeps_intent_and_never_publishes_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);intent=root/'restart-intent.json'
            for record in [dict(schema=1,component='unknown'),dict(schema=1,component='app',command='sh')]:
                intent.write_text(json.dumps(record))
                with patch.object(source,'command') as command:
                    with self.assertRaises(ValueError):source.recover(dict(work_root=str(root)))
                    command.assert_not_called()
            intent.write_text(json.dumps(dict(schema=1,component='app')))
            with patch.object(source,'command',return_value=b''), patch.object(source.time, 'monotonic', side_effect=[0, 121]):
                with self.assertRaises(RuntimeError):source.recover(dict(work_root=str(root),app=dict(name='app',root='/fixture')))
            self.assertTrue(intent.exists())

    def test_systemd_recovers_after_termination_and_at_boot(self):
        import yaml
        role=ROOT/'ansible/playbooks/roles/backup_source'
        prepare=(role/'templates/hou1-backup-prepare.service.j2').read_text()
        boot=(role/'templates/hou1-backup-recover.service.j2').read_text()
        self.assertIn('ExecStopPost=/usr/local/libexec/hou1-backup-prepare --recover',prepare)
        self.assertIn('Requires=docker.service hou1-backup-recover.service',prepare)
        self.assertIn('After=docker.service',boot)
        self.assertIn('WantedBy=multi-user.target',boot)
        self.assertIn('ExecStart=/usr/local/libexec/hou1-backup-prepare --recover',boot)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name,text in [('hou1-backup-prepare.service',prepare),('hou1-backup-recover.service',boot)]:
                (root/name).write_text(text.replace('/usr/local/libexec/hou1-backup-prepare','/usr/bin/true'))
            result=subprocess.run(['systemd-analyze','verify',str(root/'hou1-backup-prepare.service'),str(root/'hou1-backup-recover.service')],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_transport_denies_shell_arguments_and_arbitrary_commands(self):
        for cmd in ['', 'sh', 'export-v1;id', 'export-v1 extra', 'cat /etc/shadow']:
            with patch.dict(os.environ,{'SSH_ORIGINAL_COMMAND':cmd}),patch.object(gateway.sys,'argv',['gateway']),patch.object(gateway.os,'execv') as execute:
                with self.assertRaises(PermissionError):gateway.main()
                execute.assert_not_called()
        with patch.dict(os.environ,{'SSH_ORIGINAL_COMMAND':'export-v1'}),patch.object(gateway.sys,'argv',['gateway']),patch.object(gateway.os,'execv') as execute:
            gateway.main();self.assertEqual(execute.call_args.args[1],['sudo','-n','/usr/local/libexec/hou1-backup-export'])

    def test_initial_capture_retries_failure_and_then_preserves_success(self):
        import yaml
        from helpers import run_plays
        tasks = yaml.safe_load((ROOT / 'ansible/playbooks/roles/backup_source/tasks/recovery.yml').read_text())
        first = next(i for i, task in enumerate(tasks)
                     if task['name'] == 'Check whether the restored host has an initial recovery point')
        plays = []
        with tempfile.TemporaryDirectory() as directory:
            for case, status, expected, capture_enabled in [
                    ('absent', None, 1, True), ('failed-first', {'last_run_success': 0, 'last_success': 0}, 1, True),
                    ('successful', {'last_run_success': 1, 'last_success': 1234}, 0, True),
                    ('failed-later', {'last_run_success': 0, 'last_success': 1234}, 0, True),
                    ('controller-deferred', None, 0, False)]:
                root = Path(directory) / case
                root.mkdir()
                record, calls = root / 'last-export.json', root / 'calls'
                if status is not None:
                    record.write_text(json.dumps(status))
                selected = yaml.safe_load(yaml.safe_dump(tasks[first:]).replace(
                    '/var/lib/hou1-backup/last-export.json', str(record)))
                # Execute real stat/slurp/when behavior, replacing only the host service.
                for task in selected:
                    if 'ansible.builtin.systemd_service' in task:
                        del task['ansible.builtin.systemd_service']
                        task['ansible.builtin.command'] = {'argv': [
                            '/usr/bin/python3', '-c',
                            'import json; from pathlib import Path; '
                            f'Path({str(record)!r}).write_text(json.dumps({{"last_success": 1234}})); '
                            f'Path({str(calls)!r}).open("a").write("capture ")']}
                # The same inputs must retry a failed first attempt once, then be a no-op.
                checks = [{'ansible.builtin.assert': {'that':
                    f"lookup('ansible.builtin.file', '{calls}', errors='ignore') | default('', true) "
                    f"| split | length == {expected}"}}]
                plays.append({'variables': {'hou1_backup_capture_on_initialize': capture_enabled},
                              'tasks': selected + selected + checks})
            result = run_plays(plays)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_deferred_initialization_does_not_activate_services_under_capture_lock(self):
        import fcntl
        import yaml
        from helpers import run_plays
        tasks = yaml.safe_load((ROOT / 'ansible/playbooks/roles/backup_source/tasks/recovery.yml').read_text())
        names = {'Recover interrupted writers at boot and before enabling local capture',
                 'Enable nightly local capture before off-host collection'}
        selected = [task for task in tasks if task['name'] in names]
        self.assertEqual(len(selected), 2)
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / 'capture.lock'; calls = Path(folder) / 'requests.jsonl'
            fixture = []
            for task in selected:
                fixture.append({'ansible.builtin.set_fact': {
                    'service_request': task['ansible.builtin.systemd_service']}})
                fixture.append({'ansible.builtin.command': {'argv': [
                    '/usr/bin/python3', '-c',
                    'import fcntl,json,sys; from pathlib import Path; '
                    'request=json.load(sys.stdin); '
                    f'handle=Path({str(lock)!r}).open("a+"); '
                    'fcntl.flock(handle, fcntl.LOCK_EX|fcntl.LOCK_NB) if request.get("state")=="started" else None; '
                    f'Path({str(calls)!r}).open("a").write(json.dumps(request)+"\\n")'],
                    'stdin': '{{ service_request | to_json }}'}})
            # A newly installed recover service must not compete for admission.
            with lock.open('a+') as held:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = run_plays([{'variables': {'hou1_backup_capture_on_initialize': False}, 'tasks': fixture}])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            requests = [json.loads(line) for line in calls.read_text().splitlines()]
            self.assertTrue(requests[0]['enabled'])
            self.assertNotIn('enabled', requests[1])
            self.assertNotIn('state', requests[0])
            self.assertNotIn('state', requests[1])
            calls.unlink()
            # The public playbook's default still activates both services.
            result = run_plays([{'tasks': fixture}])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual([json.loads(line)['state'] for line in calls.read_text().splitlines()],
                             ['started', 'started'])

    def test_source_input_guards_run_before_policy_or_filesystem_changes(self):
        import yaml
        from helpers import guard_play, run_plays
        role=yaml.safe_load((ROOT/'ansible/playbooks/roles/backup_source/tasks/main.yml').read_text())
        guard=role[0]['block'][0]
        base=dict(hou1_backup_environment='test',cms_environment='test',authentik_environment='test',node_bootstrap=False,
                  netbird_ip='100.91.0.10',netbird_subnet='100.91.0.0/16',hou1_backup_receiver_ip='100.91.0.22',
                  hou1_backup_transport_public_key='ssh-ed25519 '+'A'*68,hou1_backup_recipient='age1'+'a'*58,
                  hou1_backup_max_archive_bytes=10,hou1_backup_minimum_free_bytes=20)
        cases=[{},dict(node_bootstrap=True),dict(hou1_backup_receiver_ip='203.0.113.1'),dict(hou1_backup_receiver_ip='100.91.0.10'),dict(authentik_environment='prod'),dict(hou1_backup_recipient=''),dict(hou1_backup_transport_public_key='ssh-ed25519 bad'),dict(hou1_backup_minimum_free_bytes=1)]
        result=run_plays([guard_play({**base,**case},[guard],guard['name'] if case else None) for case in cases])
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_policy_exact_members_port_direction_and_ownership(self):
        peers=[{'id':'h1','ip':'100.91.0.10'},{'id':'h4','ip':'100.91.0.22'}]
        groups=[{'id':'servers','name':'test-servers','peers':['h1','h4']}]
        args=(peers,[],'100.91.0.22','100.91.0.10','100.91.0.0/16','test')
        plan=policies.backup_plan(groups,*args)
        groups += [{'id':'g'+str(i),**g['body']} for i,g in enumerate(plan['groups'])]
        plan=policies.backup_plan(groups,*args);body=plan['policy']['body'];rule=body['rules'][0]
        self.assertEqual(rule['ports'],['22']);self.assertFalse(rule['bidirectional'])
        self.assertEqual(rule['sources'],['g0']);self.assertEqual(rule['destinations'],['g1'])
        with self.assertRaises(Exception):policies.backup_plan(groups,peers,[{**body,'id':'x','description':'operator-owned'}],*args[2:])
        groups[-1]['peers'].append('unwanted')
        with self.assertRaises(Exception):policies.backup_plan(groups,*args)

    def test_recovery_rejects_tar_traversal_links_and_devices(self):
        import tarfile
        for name,kind in [('../outside',tarfile.REGTYPE),('/absolute',tarfile.REGTYPE),('device',tarfile.CHRTYPE),('link',tarfile.SYMTYPE)]:
            with tempfile.TemporaryDirectory() as directory:
                root=Path(directory);path=root/'bad.tar'
                with tarfile.open(path,'w') as archive:
                    item=tarfile.TarInfo(name);item.type=kind;item.linkname='../../outside';archive.addfile(item)
                with self.assertRaises(ValueError):recovery.extract(path,root/'out',links=True)
