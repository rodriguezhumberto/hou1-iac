"""Run production Ansible tasks locally with disposable inventory and fixtures."""
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
ROLES = ROOT / 'ansible/playbooks/roles'
CI_NGINX_IMAGE = json.loads((ROOT / '.github/ci-dependencies.json').read_text())['images']['nginx']
def fixture_defaults():
    """Combine component defaults and shared inputs for isolated task fixtures.

    Real role loading and inventory precedence are covered separately. Fixture
    scenarios override this mapping in run_plays, just as before relocation.
    """
    values = {}
    for source in sorted(ROLES.glob('*/defaults/main.yml')):
        for name, value in (yaml.safe_load(source.read_text()) or {}).items():
            if name in values and values[name] != value:
                raise ValueError(f'Conflicting role defaults for {name}: {source}')
            values[name] = value
    values.update(yaml.safe_load(
        (ROOT / 'ansible/inventory/group_vars/all/vars.yml').read_text()))
    return values


DEFAULTS = fixture_defaults()


def read_task_phases(role):
    """Read entry tasks and one level of bare static phase imports.

    Nested imports and dynamic includes remain explicit, as do imports carrying
    vars, conditions, tags or other task keywords that a fixture must preserve.
    """
    task_root = ROLES / role / 'tasks'
    tasks = []
    for task in yaml.safe_load((task_root / 'main.yml').read_text()):
        source = task.get('ansible.builtin.import_tasks')
        if (set(task) == {'name', 'ansible.builtin.import_tasks'}
                and isinstance(source, str) and '{{' not in source):
            tasks.extend(yaml.safe_load((task_root / source).read_text()))
        else:
            tasks.append(task)
    return tasks


def fixture_inventory():
    """Add disposable test aliases to the supported, otherwise empty test groups."""
    inventory = yaml.safe_load((ROOT / 'ansible/inventory/inventory.yml').read_text())
    groups = inventory['all']['children']['test_env']['children']
    groups['hou1_test_init']['hosts']['test_hou1_init'] = {'ansible_host': '{{ test_vps_public_ip }}'}
    groups['hou1_test']['hosts']['test_hou1'] = {'ansible_host': '{{ netbird_ip }}'}
    return inventory


def run_plays(play_specs, extra_args=(), inventory_source=None):
    with tempfile.TemporaryDirectory() as directory:
        play = Path(directory) / 'play.yml'
        inventory = 'localhost,'
        if inventory_source is not None:
            inventory_file = Path(directory) / 'inventory.yml'
            inventory_file.write_text(yaml.safe_dump(inventory_source))
            inventory = str(inventory_file)
        defaults = yaml.safe_load(
            (ROOT / 'ansible/playbooks/hou1.yml').read_text())[0]['module_defaults']
        play.write_text(yaml.safe_dump([
            dict(hosts=spec.get('hosts', 'localhost'), gather_facts=False,
                 module_defaults=defaults,
                 vars={**DEFAULTS, 'new_user': 'test-user', 'ansible_host': '100.90.0.10', **spec.get('variables', {}),
                       'ansible_python_interpreter': sys.executable},
                 tasks=spec['tasks'])
            for spec in play_specs
        ]))
        env = {**os.environ, 'ANSIBLE_ROLES_PATH': str(ROLES),
               'ANSIBLE_FILTER_PLUGINS': str(ROOT / 'ansible/playbooks/filter_plugins'),
               'ANSIBLE_ACTION_PLUGINS': str(ROOT / 'ansible/playbooks/action_plugins'),
               'ANSIBLE_NOCOLOR': '1', 'ANSIBLE_LOCALHOST_WARNING': 'False'}
        return subprocess.run(
            ['ansible-playbook', '-i', inventory, '-c', 'local', str(play), *extra_args],
            env=env, text=True, capture_output=True, timeout=40,
        )


def run_play(variables, tasks, extra_args=(), inventory_source=None, hosts='localhost'):
    return run_plays([dict(variables=variables, tasks=tasks, hosts=hosts)],
                     extra_args, inventory_source)


def guard_play(variables, tasks, expected_guard=None):
    """Batch stateless guards, accepting only the intended assertion failure."""
    return dict(variables={**variables, 'fixture_expected_guard': expected_guard}, tasks=[
        {'block': tasks + [
            {'name': 'Require an invalid scenario to fail',
             'ansible.builtin.assert': {'that': 'fixture_expected_guard is none'}},
        ], 'rescue': [
            {'name': 'Verify the expected guard rejected this scenario',
             'ansible.builtin.assert': {'that': [
                 'fixture_expected_guard is not none',
                 'ansible_failed_task.name == fixture_expected_guard',
                 "ansible_failed_task.action == 'ansible.builtin.assert'",
                 'ansible_failed_result.evaluated_to is defined',
                 'ansible_failed_result.evaluated_to == false',
             ]}},
        ]},
    ])


def netbird_vars():
    return dict(netbird_server_group='test-servers',
                netbird_management_url='https://netbird.example.org',
                netbird_subnet='100.90.0.0/16', netbird_ip='100.90.0.10')
