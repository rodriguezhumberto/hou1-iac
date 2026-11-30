"""Start the pinned dashboard with synthetic OIDC inputs and no external network."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid

from jinja2 import Environment, StrictUndefined
import yaml

from helpers import ROLES


@unittest.skipUnless(shutil.which('docker'), 'Docker is needed for dashboard runtime validation')
class DashboardImageTest(unittest.TestCase):
    def test_pinned_image_starts_and_retains_the_embedded_issuer_inputs(self):
        if subprocess.run(['docker', 'info'], capture_output=True, timeout=15).returncode:
            self.skipTest('Docker daemon unavailable')
        role = ROLES / 'netbird_control_plane'
        image = yaml.safe_load((role / 'defaults/main.yml').read_text())['netbird_dashboard_image']
        self.assertRegex(image, r'^netbirdio/dashboard:v[0-9.]+@sha256:[a-f0-9]{64}$')
        content = Environment(undefined=StrictUndefined).from_string(
            (role / 'templates/dashboard.env.j2').read_text()).render(netbird_domain='vpn.example.invalid')
        name = 'dashboard-image-fixture-' + uuid.uuid4().hex[:10]
        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder) / 'dashboard.env'
            env.write_text(content)
            try:
                subprocess.run(['docker', 'run', '-d', '--name', name, '--network', 'none',
                                '--env-file', str(env), image], capture_output=True, check=True, timeout=180)
                for _ in range(60):
                    page = subprocess.run(['docker', 'exec', name, 'wget', '-qO-',
                                           'http://127.0.0.1/index.html'], capture_output=True, timeout=5)
                    config = subprocess.run(['docker', 'exec', name, 'cat',
                                             '/usr/share/nginx/html/OidcTrustedDomains.js'],
                                            capture_output=True, timeout=5)
                    if page.returncode == 0 and b'https://vpn.example.invalid' in config.stdout:
                        break
                    time.sleep(.5)
                else:
                    self.fail('Pinned dashboard failed startup or runtime OIDC substitution')
                self.assertIn(b'<html', page.stdout)
                subprocess.run(['docker', 'exec', name, 'nginx', '-t'],
                               capture_output=True, check=True, timeout=10)
            finally:
                subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=30)
