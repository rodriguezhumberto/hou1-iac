"""Check cross-role ownership and controller-side secret loading without Ansible."""

from collections import defaultdict
import re
import unittest

import yaml

from helpers import ROLES


PLAYBOOKS = ROLES.parent


TASK_SECTIONS = ('pre_tasks', 'tasks', 'post_tasks', 'handlers', 'block', 'rescue', 'always')
ITEM = re.compile(r'{{\s*item(?:\.(\w+))?\s*}}')


def walk_tasks(tasks, no_log=False):
    for task in tasks:
        hidden = task.get('no_log', no_log)
        yield task, hidden
        for section in TASK_SECTIONS:
            yield from walk_tasks(task.get(section, ()), hidden)


def destinations(task):
    for action in ('template', 'copy'):
        arguments = task.get('ansible.builtin.' + action, task.get(action))
        if not isinstance(arguments, dict) or not isinstance(arguments.get('dest'), str):
            continue
        path = arguments['dest']
        match = ITEM.search(path)
        if match is None:
            yield re.sub(r'{{\s*(\w+)\s*}}', r'{{ \1 }}', path)
            continue
        loop = task.get('loop')
        if not isinstance(loop, list):
            continue
        for item in loop:
            if match[1] and isinstance(item, dict):
                item = item.get(match[1])
            if isinstance(item, str):
                yield re.sub(r'{{\s*(\w+)\s*}}', r'{{ \1 }}', ITEM.sub(lambda _: item, path))


class RoleContractTest(unittest.TestCase):
    def test_copy_and_template_destinations_have_one_role_owner(self):
        paths = defaultdict(dict)
        for section in ('tasks', 'handlers'):
            for source in sorted(ROLES.glob(f'*/{section}/**/*.yml')):
                owner = source.relative_to(ROLES).parts[0]
                for task, _ in walk_tasks(yaml.safe_load(source.read_text()) or ()):
                    for destination in destinations(task):
                        paths[destination][owner] = source.relative_to(ROLES)
        duplicates = {path: sorted(owners.values()) for path, owners in paths.items() if len(owners) > 1}
        self.assertEqual(duplicates, {})

    def test_backup_installs_only_the_shared_verifier_before_activating_capture(self):
        deployment = yaml.safe_load((ROLES / 'application_image/tasks/main.yml').read_text())
        recovery = yaml.safe_load((ROLES / 'backup_source/tasks/recovery.yml').read_text())
        pipeline = next(task for task in recovery if 'ansible.builtin.import_role' in task)
        role = pipeline['ansible.builtin.import_role']
        self.assertEqual(role['name'], 'application_image')
        self.assertIs(role['public'], False)
        tasks_from = role['tasks_from']
        self.assertTrue(any(task.get('ansible.builtin.import_tasks') == tasks_from for task in deployment))
        installer = yaml.safe_load((ROLES / 'application_image/tasks' / tasks_from).read_text())
        self.assertEqual([path for task in installer for path in destinations(task)],
                         ['/usr/local/libexec/hou1-application-artifact.py'])
        self.assertEqual([set(task) - {'name'} for task in installer],
                         [{'ansible.builtin.file'}, {'ansible.builtin.copy'}])
        self.assertLess(recovery.index(pipeline), next(
            index for index, task in enumerate(recovery) if 'ansible.builtin.systemd_service' in task))

    def test_sops_loaders_suppress_logs_even_inside_blocks(self):
        sources = [*PLAYBOOKS.glob('*.yml'), *PLAYBOOKS.glob('tasks/**/*.yml'),
                   *ROLES.glob('*/tasks/**/*.yml'), *ROLES.glob('*/handlers/**/*.yml')]
        checked = 0
        for source in sorted(sources):
            for task, no_log in walk_tasks(yaml.safe_load(source.read_text()) or ()):
                if 'community.sops.load_vars' in task:
                    checked += 1
                    self.assertIs(no_log, True, f'{source.relative_to(PLAYBOOKS)}: {task.get("name", "")}')
        self.assertGreater(checked, 0)
