"""Exercise offline discovery, precedence and rejection of ambiguous scan targets."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('dependency_inventory', ROOT / 'scripts/dependency_inventory.py')
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)


class DependencyInventoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.role = self.root / 'ansible/playbooks/roles/component/defaults/main.yml'
        self.shared = self.root / 'ansible/inventory/group_vars/all/vars.yml'
        self.write(self.role, {'component_image': 'example/component:1.0'})
        self.write(self.shared, {'component_version': '2.0'})

    def write(self, path, values):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(values))

    def test_shared_precedence_nested_scalar_and_source_attribution(self):
        self.write(self.shared, {'version': '2.0', 'selected': '{{ version }}',
                                'component_image': 'example/component:{{ selected }}'})
        records = inventory.collect(self.root)
        self.assertEqual(records, [{'source': str(self.shared.relative_to(self.root)),
                                   'variable': 'component_image', 'image': 'example/component:2.0'}])

    def test_new_mapping_members_are_discovered_without_a_second_version_list(self):
        self.write(self.shared, {'component_images': {'first': 'example/first:1',
                                                     'new': 'example/new@sha256:' + 'a' * 64}})
        self.assertEqual({record['variable'] for record in inventory.collect(self.root)},
                         {'component_image', 'component_images.first', 'component_images.new'})

    def test_unknown_cyclic_and_executable_expressions_fail(self):
        for image, extra in [('example/component:{{ missing }}', {}),
                             ('example/component:{{ version }}', {'version': '{{ version }}'}),
                             ("example/component:{{ lookup('pipe', 'id') }}", {}),
                             ('example/component:${VERSION}', {}),
                             ('example/component:{{ version }}', {'version': []})]:
            with self.subTest(image=image):
                self.write(self.shared, {'component_image': image, **extra})
                with self.assertRaises(ValueError):
                    inventory.collect(self.root)

    def test_invalid_references_and_missing_versions_fail(self):
        for image in ['example/component', 'example/component:', 'example:5000/component',
                      'example/component:1\nINJECT=1',
                      'example/component:1@sha256:bad', 'example/component:1;id', '', 123]:
            with self.subTest(image=image):
                self.write(self.shared, {'component_image': image})
                with self.assertRaises(ValueError):
                    inventory.collect(self.root)

    def test_empty_image_maps_and_conflicting_defaults_fail(self):
        self.write(self.shared, {'component_images': {}})
        with self.assertRaises(ValueError):
            inventory.collect(self.root)
        self.write(self.shared, {})
        other = self.root / 'ansible/playbooks/roles/other/defaults/main.yml'
        self.write(other, {'component_image': 'example/component:3'})
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            inventory.collect(self.root)

    def test_only_public_declaration_files_are_read(self):
        self.write(self.root / 'ansible/inventory/group_vars/all/private.enc.yml',
                   {'component_image': 'private.example.invalid/secret:99'})
        self.assertEqual(inventory.collect(self.root)[0]['image'], 'example/component:1.0')

    def test_repository_targets_and_cli_work_outside_repository(self):
        records = inventory.collect()
        names = {record['variable'] for record in records}
        self.assertEqual(names, {'authentik_image', 'authentik_postgres_image',
                                'authentik_certbot_image', 'netbird_certbot_image',
                                'netbird_server_image', 'netbird_dashboard_image', 'images.nginx'})
        server = next(record for record in records if record['variable'] == 'netbird_server_image')
        shared = yaml.safe_load((ROOT / 'ansible/inventory/group_vars/all/vars.yml').read_text())
        self.assertEqual(server['image'], f"netbirdio/netbird-server:{shared['netbird_version']}")
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/dependency_inventory.py'),
                                 '--format', 'images'], cwd=self.root,
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(), sorted({record['image'] for record in records}))
        self.assertEqual(len(json.loads(subprocess.check_output(
            [sys.executable, str(ROOT / 'scripts/dependency_inventory.py')], cwd=self.root))['images']),
            len(records))
