"""Artifact identity, Compose migration and temporary registry credential boundaries."""
import base64
import copy
from contextlib import closing
import importlib.util
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

from helpers import ROLES, read_task_phases, guard_play, run_plays
import test_host_recovery as host
import test_recovery_drill as drill

spec = importlib.util.spec_from_file_location('artifact', ROLES / 'application_image/files/artifact.py')
artifact = importlib.util.module_from_spec(spec)
spec.loader.exec_module(artifact)
REVISION = 'a' * 40
IMAGE = artifact.REPOSITORY + '@sha256:' + 'b' * 64
IMAGE_ID = 'sha256:' + 'c' * 64


def receipt(revision=REVISION):
    return dict(schema=1, image=IMAGE, revision=revision, platform='linux/amd64', image_id=IMAGE_ID)


def image_info():
    return dict(Id=IMAGE_ID, Architecture='amd64', Os='linux', RepoDigests=[IMAGE],
                Config=dict(User='appuser', Labels={
                    'org.opencontainers.image.revision': REVISION,
                    'org.opencontainers.image.source': artifact.SOURCE,
                    'io.pearlandpaws.staff-offboarding-schema': '1'}))


def signed_receipt(root, revision=REVISION, image=IMAGE, **changes):
    key = root / 'fixture-release-private.pem'
    message = root / 'fixture-release-statement.json'
    if not key.exists():
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', str(key)], check=True)
    public = subprocess.check_output(['openssl', 'pkey', '-in', str(key), '-pubout', '-outform', 'DER'])
    selected = {**receipt(revision), 'image': image}
    statement = dict(schema=1, image=selected['image'], revision=revision, platform='linux/amd64',
                     repository=artifact.SOURCE.removeprefix('https://github.com/'),
                     workflow='.github/workflows/validate.yml', ref='refs/heads/main',
                     event='workflow_dispatch', run_id='123', run_attempt='1')
    statement.update(changes)
    message.write_text(json.dumps(statement, sort_keys=True, separators=(',', ':')))
    signature = subprocess.check_output(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', str(key),
                                        '-in', str(message)])
    return ({**selected, 'schema': 2, 'provenance': {'statement': statement, 'signature':
             'vault:v1:' + base64.b64encode(signature).decode()}},
            {'v1': base64.b64encode(public[-32:]).decode()})


def write_saved_receipt(payload, selected):
    metadata = json.loads((payload / 'recovery.json').read_text())
    metadata['application_image'] = selected
    (payload / 'recovery.json').write_text(json.dumps(metadata))
    (payload / 'app-config/application-image.json').write_text(json.dumps(selected))


def add_receipt(payload, revision, selected=None):
    selected = receipt(revision) if selected is None else selected
    write_saved_receipt(payload, selected)
    compose_path = payload / 'app-config/docker-compose.yml'
    config = yaml.safe_load(compose_path.read_text())
    config['services']['astro-app'].pop('build', None)
    config['services']['astro-app']['image'] = selected['image']
    compose_path.write_text(yaml.safe_dump(config))
    (payload / 'app-config/docker-compose.override.yml').write_text('services: {}\n')


class CareSchemaAdmissionTest(unittest.TestCase):
    def test_contact_only_backup_requires_the_care_key(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'forms.db'
            with closing(sqlite3.connect(database)) as db:
                db.execute('CREATE TABLE care_contact_payloads (id INTEGER)')
                self.assertFalse(artifact.records_require_care_key(database))
                db.execute('INSERT INTO care_contact_payloads VALUES (1)')
                db.commit()
                self.assertTrue(artifact.records_require_care_key(database))

    def test_encrypted_questionnaires_or_retrievable_invites_require_the_care_key(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'forms.db'
            db = sqlite3.connect(database)
            try:
                db.executescript(
                    'CREATE TABLE care_questionnaire_invites (secret TEXT);'
                    'INSERT INTO care_questionnaire_invites VALUES (NULL);'
                )
                self.assertFalse(artifact.records_require_care_key(database))
                db.executescript("UPDATE care_questionnaire_invites SET secret = 'encrypted-fixture';")
                self.assertTrue(artifact.records_require_care_key(database))
                db.executescript(
                    'DELETE FROM care_questionnaire_invites;'
                    'CREATE TABLE care_intake_payloads (id INTEGER);'
                    'INSERT INTO care_intake_payloads VALUES (1);'
                )
                self.assertTrue(artifact.records_require_care_key(database))
            finally:
                db.close()

    def test_newer_database_refuses_unlabelled_or_older_images(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'forms.db'
            artifact.verify_care_schema(database, {})
            db = sqlite3.connect(database)
            try:
                db.executescript('CREATE TABLE care_schema (version INTEGER); INSERT INTO care_schema VALUES (4);')
                artifact.verify_care_schema(database, {})
                db.executescript('INSERT INTO care_schema VALUES (5), (6), (7);')
                for labels in ({}, {'io.staff-app.care-schema-max': '6'}):
                    with self.assertRaisesRegex(ValueError, 'database care schema'):
                        artifact.verify_care_schema(database, labels)
                artifact.verify_care_schema(database, {'io.staff-app.care-schema-max': '7'})
                db.executescript('INSERT INTO care_schema VALUES (8), (9);')
                with self.assertRaisesRegex(ValueError, 'database care schema'):
                    artifact.verify_care_schema(database, {'io.staff-app.care-schema-max': '8'})
                artifact.verify_care_schema(database, {'io.staff-app.care-schema-max': '9'})
            finally:
                db.close()


class ApplicationArtifactTest(unittest.TestCase):
    def test_signed_production_releases_verify_offline_and_can_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current, keys = signed_receipt(root)
            previous_revision = 'e' * 40
            previous, _ = signed_receipt(root, previous_revision, IMAGE.replace('b' * 64, 'e' * 64), run_id='122')
            for selected in (current, previous):
                info = image_info()
                info['RepoDigests'] = [selected['image']]
                info['Config']['Labels']['org.opencontainers.image.revision'] = selected['revision']
                info['Id'] = 'sha256:' + 'f' * 64
                with patch.object(artifact, 'run', return_value=json.dumps([info]).encode()) as docker:
                    self.assertEqual(artifact.verify_saved(selected, selected['revision'], keys=keys,
                                                          pull=True, require_provenance=True),
                                     {**selected, 'image_id': info['Id']})
                    docker.assert_any_call('docker', 'pull', '--platform', 'linux/amd64', selected['image'])

            lab, _ = signed_receipt(root, ref='refs/heads/test-release/fixture')
            wrong_workflow, _ = signed_receipt(root, workflow='.github/workflows/other.yml')
            wrong_repo, _ = signed_receipt(root, repository='owner/other')
            changed = copy.deepcopy(current)
            changed['provenance']['statement']['run_id'] = '999'
            for selected, trust in [(receipt(), keys), (lab, keys), (wrong_workflow, keys), (wrong_repo, keys),
                                    (changed, keys), (current, {}), (current, {'v1': 'A' * 43 + '='})]:
                with self.subTest(selected=selected, trust=trust), patch.object(artifact, 'run') as docker:
                    with self.assertRaises(ValueError):
                        artifact.verify_saved(selected, REVISION, pull=True, keys=trust, require_provenance=True)
                    docker.assert_not_called()
            proof = current['provenance']
            for image, revision in [(IMAGE.replace('b' * 64, 'c' * 64), REVISION), (IMAGE, previous_revision)]:
                with self.assertRaises(ValueError):
                    artifact.verify_provenance(proof, keys, image, revision)

    def test_production_ansible_guard_rejects_unsigned_lab_receipts(self):
        role = ROLES / 'application_image'
        tasks = yaml.safe_load((role / 'tasks/main.yml').read_text())
        guard = next(task for task in tasks if task['name'] == 'Verify signed release proof before requesting registry access')
        retain = next(task for task in tasks if task['name'] == 'Retain only the verified nonsecret artifact identity')
        with tempfile.TemporaryDirectory() as directory:
            signed, keys = signed_receipt(Path(directory))
            base = dict(role_path=str(role), application_image_reference=IMAGE, application_image_revision=REVISION,
                        application_image_provenance_keys=keys,
                        application_image_command_result={'stdout': json.dumps(receipt())})
            accepted = {'ansible.builtin.assert': {'that': [
                'application_image_verified.schema == 2',
                'application_image_verified.provenance == application_image_provenance',
            ]}}
            unsigned = {'ansible.builtin.assert': {'that': [
                'application_image_proof is skipped', 'application_image_verified.schema == 1',
                'application_image_verified.provenance is undefined',
            ]}}
            result = run_plays([
                dict(variables={**base, 'cms_environment': 'production', 'application_image_require_provenance': True,
                                'application_image_provenance': signed['provenance']},
                     tasks=[guard, retain, accepted]),
                dict(variables={**base, 'cms_environment': 'test', 'application_image_provenance': signed['provenance']},
                     tasks=[guard, retain, accepted]),
                dict(variables={**base, 'cms_environment': 'test', 'application_image_require_provenance': True},
                     tasks=[guard, retain, unsigned]),
                dict(variables={**base, 'cms_environment': 'production'}, tasks=[guard, retain, unsigned]),
            ])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for selected in [{'cms_environment': 'production', 'application_image_require_provenance': True},
                             {'cms_environment': 'test', 'application_image_provenance': {'statement': {}}}]:
                with self.subTest(selected=selected):
                    rejected = run_plays([dict(variables={**base, **selected},
                                               tasks=[guard, {'ansible.builtin.debug': {'msg': 'START REGISTRY OPERATION'}}])])
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn('Production release proof could not be verified', rejected.stdout)
                    self.assertNotIn('START REGISTRY OPERATION', rejected.stdout)

    def test_recovered_single_branch_checkout_can_fetch_the_next_exact_release(self):
        task = next(task for task in read_task_phases('webstack') if 'git' in task)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'source'; checkout = root / 'checkout'; mirror = root / 'mirror.git'
            def git(*args):
                return subprocess.check_output(['git', *map(str, args)], stderr=subprocess.DEVNULL, text=True).strip()
            git('init', '--initial-branch=recovery', source)
            git('-C', source, 'config', 'user.name', 'Release fixture')
            git('-C', source, 'config', 'user.email', 'fixture@example.invalid')
            (source / 'README').write_text('old recovery release\n')
            git('-C', source, 'add', 'README'); git('-C', source, 'commit', '-m', 'old')
            git('clone', '--single-branch', '--branch', 'recovery', source, checkout)
            (source / 'README').write_text('new CI release\n')
            git('-C', source, 'commit', '-am', 'new')
            git('-C', source, 'branch', '-m', 'release')
            revision = git('-C', source, 'rev-parse', 'HEAD')
            git('clone', '--bare', source, mirror)
            self.assertIn('refs/heads/recovery:', git('-C', checkout, 'config', '--get', 'remote.origin.fetch'))
            result = run_plays([dict(variables={'app_repo_pat': str(mirror), 'app_source_directory': str(checkout),
                                                'application_image_revision': revision}, tasks=[task])])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(git('-C', checkout, 'rev-parse', 'HEAD'), revision)

    def test_existing_node_image_update_preserves_runtime_and_rejects_missing_file(self):
        tasks = read_task_phases('webstack')
        names = ['Check the retained runtime file for an image-only update',
                 'Require an existing regular runtime file before preserving it',
                 'Inject production .env file for Astro']
        selected = [task for task in tasks if task['name'] in names]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = root / '.env'; original = b'FIXTURE=preserve-existing-runtime\n'
            env.write_bytes(original)
            env.chmod(0o640)
            original_mtime = env.stat().st_mtime_ns
            variables = dict(app_directory=directory, webstack_preserve_runtime_environment=True)
            result = run_plays([dict(variables=variables, tasks=selected)])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(env.read_bytes(), original)
            self.assertEqual(env.stat().st_mode & 0o777, 0o640)
            self.assertEqual(env.stat().st_mtime_ns, original_mtime)
            env.unlink()
            result = run_plays([dict(variables=variables, tasks=selected)])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Require an existing regular runtime file before preserving it', result.stdout)
            retained = root / 'retained.env'
            retained.write_bytes(original)
            env.symlink_to(retained)
            result = run_plays([dict(variables=variables, tasks=selected)])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Require an existing regular runtime file before preserving it', result.stdout)
            self.assertTrue(env.is_symlink())
            self.assertEqual(retained.read_bytes(), original)

    def test_tagged_webstack_deployment_cannot_skip_artifact_verification(self):
        variables = dict(application_image_reference='mutable:latest', application_image_revision='main',
                         deploy_ref='main', application_image_registry_secret_source='/fixture/pull.enc.json',
                         application_image_registry_age_key_file='/fixture/scoped.agekey')
        tags = ['deploy', 'webstack', 'ssl']
        task = {'ansible.builtin.import_role': {'name': 'webstack'}, 'tags': tags}
        for tag in tags:
            with self.subTest(tag=tag):
                result = run_plays([dict(variables=variables, tasks=[task])], extra_args=['--tags', tag])
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('Require a CI digest and matching immutable source selection', result.stdout)

    def test_ansible_rejects_mutable_or_mismatched_source_selections_before_pull(self):
        task = yaml.safe_load((ROLES / 'application_image/tasks/main.yml').read_text())[0]
        valid = dict(application_image_reference=IMAGE, application_image_revision=REVISION, deploy_ref=REVISION,
                     application_image_registry_secret_source='/private/pull.enc.json',
                     application_image_registry_age_key_file='/private/scoped.agekey')
        scenarios = [(valid, None)] + [({**valid, **change}, task['name']) for change in [
            {'application_image_reference': artifact.REPOSITORY + ':latest'},
            {'application_image_revision': 'main'}, {'deploy_ref': 'd' * 40},
            {'application_image_registry_secret_source': ''}]]
        result = run_plays([guard_play(values, [task], expected) for values, expected in scenarios])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_mutable_and_untrusted_references_fail_before_any_docker_call(self):
        with patch.object(artifact, 'run') as run:
            for image, revision in [(artifact.REPOSITORY + ':latest', REVISION),
                                    (IMAGE.replace('ghcr.io', 'registry.example.invalid'), REVISION),
                                    (IMAGE + '\n', REVISION), (IMAGE, 'main')]:
                with self.subTest(image=image), self.assertRaises(ValueError):
                    artifact.verify(image, revision, pull=True)
            run.assert_not_called()

    def test_actual_image_identity_and_runtime_contract_are_checked(self):
        info = image_info()
        with patch.object(artifact, 'run', return_value=json.dumps([info]).encode()):
            self.assertEqual(artifact.verify(IMAGE, REVISION), receipt())
        scenarios = []
        for key, value in [('Architecture', 'arm64'), ('RepoDigests', [])]:
            bad = copy.deepcopy(info); bad[key] = value; scenarios.append(bad)
        for key, value in [('User', 'root'), ('Labels', {'org.opencontainers.image.revision': 'd' * 40})]:
            bad = copy.deepcopy(info); bad['Config'][key] = value; scenarios.append(bad)
        for bad in scenarios:
            with patch.object(artifact, 'run', return_value=json.dumps([bad]).encode()), self.assertRaises(ValueError):
                artifact.verify(IMAGE, REVISION)

    def test_backup_rejects_a_running_artifact_different_from_the_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'application-image.json').write_text(json.dumps(receipt()))
            (root / 'docker-compose.yml').write_text(yaml.safe_dump({'services': {'astro-app': {'image': IMAGE}}}))
            (root / 'docker-compose.override.yml').write_text('services: {}\n')
            def command(*argv):
                if argv[0] == 'git': return REVISION.encode()
                if 'compose' in argv: return b'container-id'
                if argv[1] == 'image': return json.dumps([image_info()]).encode()
                return json.dumps([dict(Image='sha256:' + 'd' * 64, Config={'Image': IMAGE})]).encode()
            with patch.object(artifact, 'run', side_effect=command), self.assertRaises(ValueError):
                artifact.running(root)
            (root / 'application-image.json').unlink()
            with patch.object(artifact, 'run', side_effect=command), self.assertRaises(ValueError):
                artifact.running(root)

    def test_recovery_preserves_manifest_identity_across_docker_image_stores(self):
        info = image_info(); info['Id'] = IMAGE.rsplit('@', 1)[1]
        with patch.object(artifact, 'run', return_value=json.dumps([info]).encode()) as docker:
            local = artifact.verify_saved(receipt(), REVISION)
        self.assertEqual(local, {**receipt(), 'image_id': info['Id']})
        self.assertEqual(docker.call_args.args, ('docker', 'image', 'inspect', IMAGE))
        info['RepoDigests'] = [artifact.REPOSITORY + '@sha256:' + 'd' * 64]
        with patch.object(artifact, 'run', return_value=json.dumps([info]).encode()), self.assertRaises(ValueError):
            artifact.verify_saved(receipt(), REVISION)

    def test_image_compose_preserves_storage_ingress_and_other_services(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = dict(services={
                'astro-app': dict(build={'context': '.'}, volumes=['./database:/var/data'],
                                  environment=['HOST=0.0.0.0'], networks=['app-network']),
                'nginx': dict(image='nginx:1.28.0-alpine', ports=['443:443'], networks=['app-network'])},
                networks={'app-network': {'driver': 'bridge'}})
            path = root / 'docker-compose.yml'; path.write_text(yaml.safe_dump(config))
            result = run_plays([dict(variables={'app_directory': directory, 'app_source_directory': directory, 'application_image_reference': IMAGE},
                                    tasks=[{'ansible.builtin.import_tasks': str(ROLES / 'webstack/tasks/image-compose.yml')}])])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            expected = copy.deepcopy(config)
            expected['services']['astro-app'].pop('build')
            expected['services']['astro-app']['image'] = IMAGE
            self.assertEqual(yaml.safe_load(path.read_text()), expected)

    def test_registry_credentials_are_removed_even_when_the_operation_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in {
                'sops': '#!/bin/sh\nprintf \'{"GHCR_USERNAME":"fixture","GHCR_TOKEN":"private-fixture-token"}\'\n',
                'docker': '#!/bin/sh\ncat > /dev/null\nprintf "%s" "$DOCKER_CONFIG" > "$FIXTURE_RECEIPT"\nprintf "fixture-auth" > "$DOCKER_CONFIG/config.json"\n',
            }.items():
                path = root / name; path.write_text(body); path.chmod(0o755)
            capture = root / 'auth-path'
            tasks = [{'block': [{'ansible.builtin.include_role': {'name': 'application_image', 'tasks_from': 'registry-command'}}],
                      'rescue': [{'ansible.builtin.assert': {'that': "ansible_failed_task.name == 'Run the fixed artifact operation with temporary registry access'"}}],
                      'environment': {'PATH': directory + ':' + os.environ['PATH'], 'FIXTURE_RECEIPT': str(capture)}}]
            result = run_plays([dict(variables={
                'application_image_registry_secret_source': '/fixture/secrets.enc.json',
                'application_image_registry_age_key_file': '/fixture/scoped.agekey',
                'application_image_command_argv': ['false']}, tasks=tasks)])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn('private-fixture-token', result.stdout + result.stderr)
            self.assertTrue(capture.is_file())
            self.assertFalse(Path(capture.read_text()).exists())

    def test_digest_backed_replacement_needs_no_build_base_and_never_prepares_a_dockerfile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cfg, payload, bundle, lock_path = host.HostRecoveryPreparationTest().fixture(root)
            add_receipt(payload, cfg['staff_revision'])
            lock = json.loads(lock_path.read_text()); lock.pop('node'); lock['astro-app'] = IMAGE
            lock_path.write_text(json.dumps(lock))
            vpn_path = payload / 'netbird-files/compose.yaml'
            vpn = yaml.safe_load(vpn_path.read_text())
            vpn['services']['netbird-server']['image'] = lock['netbird-server']
            vpn_path.write_text(yaml.safe_dump(vpn))
            output = root / 'prepared'
            host.prepare.prepare(cfg, payload, bundle, lock_path, output)
            self.assertFalse((output / 'Dockerfile.recovery').exists())
            request = json.loads((output / 'request.json').read_text())
            self.assertEqual(request['application_image'], receipt(cfg['staff_revision']))
            self.assertEqual(json.loads((output / 'app.compose.json').read_text())['services']['astro-app']['image'], IMAGE)
            metadata_path = payload / 'recovery.json'
            metadata = json.loads(metadata_path.read_text()); metadata.pop('application_image')
            metadata_path.write_text(json.dumps(metadata))
            with self.assertRaises(ValueError):
                artifact.saved(payload, cfg['staff_revision'])

    def test_component_recovery_uses_the_saved_artifact_and_rejects_source_build_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = drill.RecoveryPreparationTest().fixture(root / 'payload')
            add_receipt(payload, REVISION)
            output = root / 'prepared'
            drill.prepare.prepare(drill.request(), payload, output)
            self.assertEqual(json.loads((output / 'drill-input.json').read_text())['application_image'], receipt())
            self.assertEqual(json.loads((output / 'compose.json').read_text())['services']['astro-app']['image'], IMAGE)
            (payload / 'app-config/docker-compose.override.yml').write_text('services:\n  astro-app:\n    build: .\n')
            with self.assertRaises(ValueError):
                artifact.saved(payload, REVISION)

    def test_component_recovery_requires_trust_for_a_signed_point(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = drill.RecoveryPreparationTest().fixture(root / 'payload')
            signed, keys = signed_receipt(root)
            add_receipt(payload, REVISION, signed)
            output = root / 'prepared'
            with self.assertRaisesRegex(ValueError, 'not in the trusted key ring'):
                drill.prepare.prepare(drill.request(), payload, output)
            self.assertFalse(output.exists())
            drill.prepare.prepare({**drill.request(), 'application_image_provenance_keys': keys}, payload, output)
            staged = json.loads((output / 'drill-input.json').read_text())
            self.assertEqual(staged['application_image'], signed)
            self.assertEqual(staged['application_image_provenance_keys'], keys)

    def test_digest_component_phase_pulls_the_saved_image_without_any_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ['build.py', 'runtime.py', 'proxy_trust.py']:
                (root / name).write_text((ROLES / 'recovery_drill/files' / name).read_text())
            (root / 'artifact.py').write_text((ROLES / 'application_image/files/artifact.py').read_text())
            (root / 'drill-input.json').write_text(json.dumps(dict(project='fixture', staff_revision=REVISION, application_image=receipt())))
            (root / 'compose.json').write_text(json.dumps({'services': {'astro-app': {'image': IMAGE}}}))
            destination_image = image_info(); destination_image['Id'] = IMAGE.rsplit('@', 1)[1]
            response = root / 'image.json'; response.write_text(json.dumps([destination_image]))
            log = root / 'commands'
            docker = root / 'docker'
            docker.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$COMMAND_LOG"\ncase "$1 $2" in\n "pull --platform") exit 0;;\n "image inspect") cat "$IMAGE_RESPONSE";;\n *) exit 91;;\nesac\n')
            docker.chmod(0o755)
            env = {**os.environ, 'PATH': directory + ':' + os.environ['PATH'], 'COMMAND_LOG': str(log), 'IMAGE_RESPONSE': str(response)}
            result = subprocess.run([sys.executable, str(root / 'build.py')], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads((root / 'build-report.json').read_text())
            self.assertFalse(report['host_build'])
            self.assertEqual(report['application_image'], {**receipt(), 'image_id': destination_image['Id']})
            self.assertEqual(json.loads((root / 'drill-input.json').read_text())['app_image'], destination_image['Id'])
            self.assertEqual(log.read_text().splitlines(), ['pull --platform linux/amd64 ' + IMAGE, 'image inspect ' + IMAGE])
            self.assertFalse((root / 'build').exists())
