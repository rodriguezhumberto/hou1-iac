"""Retire only the application's removed monitoring containers; retain all volumes."""
import json
import os
from pathlib import Path
import tempfile
import unittest

import yaml

from helpers import ROLES, run_play


DOCKER = '''#!/usr/bin/env python3
import json, os, pathlib, sys
path = pathlib.Path(os.environ['RETIRE_STATE'])
state = json.loads(path.read_text())
args = sys.argv[1:]
with open(os.environ['RETIRE_LOG'], 'a') as log:
    log.write(json.dumps(args) + '\\n')
if args[0] == 'ps':
    filters = [args[i+1].removeprefix('label=').split('=', 1)
               for i, value in enumerate(args) if value == '--filter']
    for container in state['containers']:
        if all(container['labels'].get(key) == value for key, value in filters):
            print(container['id'])
elif args[0] in ('stop', 'rm'):
    target = next(c for c in state['containers'] if c['id'] == args[-1])
    if args[0] == 'stop':
        if state.get('fail_stop'): sys.exit(1)
        target['running'] = False
    else:
        assert args == ['rm', target['id']], 'Never remove volumes or force removal'
        assert not target['running'], 'Stop before removal'
        state['containers'].remove(target)
    path.write_text(json.dumps(state))
else:
    sys.exit('Unexpected Docker operation')
'''


class MonitoringRetirementTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'docker').write_text(DOCKER)
        (self.bin / 'docker').chmod(0o700)
        self.state = self.root / 'state.json'
        self.log = self.root / 'calls.jsonl'
        self.app = str(self.root / 'app')
        containers = []
        for name, project, directory, service in [
                ('retired', 'site', self.app, 'uptime-kuma'),
                ('foreign', 'other-site', self.app, 'uptime-kuma'),
                ('other-directory', 'site', self.app + '-old', 'uptime-kuma'),
                ('backend', 'site', self.app, 'astro-app')]:
            containers.append({'id': name, 'running': True, 'labels': {
                'com.docker.compose.project': project,
                'com.docker.compose.project.working_dir': directory,
                'com.docker.compose.service': service}})
        self.state.write_text(json.dumps({'containers': containers,
                                         'volumes': {'uptime-kuma-data': 'saved-monitoring-data'}}))

    def retire(self, project='site', services=None):
        tasks = yaml.safe_load((ROLES / 'webstack/tasks/retire-monitoring.yml').read_text())
        return run_play({
            'app_directory': self.app,
            'cms_compose_config': {'stdout': json.dumps({'name': project, 'services':
                services if services is not None else {'astro-app': {}, 'nginx': {}}})},
        }, [{'block': tasks, 'environment': {
            'PATH': str(self.bin) + ':' + os.environ['PATH'],
            'RETIRE_STATE': str(self.state), 'RETIRE_LOG': str(self.log)}}])

    def test_retirement_is_scoped_retryable_and_preserves_data(self):
        for _ in range(2):
            result = self.retire()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            state = json.loads(self.state.read_text())
            self.assertEqual([c['id'] for c in state['containers']],
                             ['foreign', 'other-directory', 'backend'])
            self.assertTrue(all(c['running'] for c in state['containers']))
            self.assertEqual(state['volumes'], {'uptime-kuma-data': 'saved-monitoring-data'})
        mutations = [call for call in map(json.loads, self.log.read_text().splitlines()) if call[0] != 'ps']
        self.assertEqual(mutations, [['stop', '--time', '30', 'retired'], ['rm', 'retired']])

    def test_failed_stop_prevents_removal(self):
        state = json.loads(self.state.read_text())
        state['fail_stop'] = True
        self.state.write_text(json.dumps(state))
        result = self.retire()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.state.read_text()), state)
        self.assertFalse(any(json.loads(line)[0] == 'rm' for line in self.log.read_text().splitlines()))

    def test_invalid_project_or_still_declared_service_fails_before_docker(self):
        for project, services in [('', None), ('site', {'uptime-kuma': {}})]:
            result = self.retire(project, services)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(self.log.exists())

    def test_deployment_retires_only_after_success_and_outside_bootstrap(self):
        tasks = yaml.safe_load((ROLES / 'webstack/tasks/deploy.yml').read_text())
        retire = next(task for task in tasks if task.get('ansible.builtin.import_tasks') == 'retire-monitoring.yml')
        deploy = next(task for task in tasks if task.get('register') == 'webstack_activation')
        self.assertLess(tasks.index(deploy), tasks.index(retire))
        self.assertEqual(retire['when'], [
            'not (webstack_bootstrap_ingress_only | default(false) | bool)',
            "'uptime-kuma' not in (cms_compose_config.stdout | from_json).services"])
        self.assertNotIn('uptime-kuma', deploy['ansible.builtin.command'])
        self.assertNotIn('uptime-kuma', (ROLES / 'webstack/templates/hou1-webstack.service.j2').read_text())
