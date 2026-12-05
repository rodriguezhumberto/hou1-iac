from pathlib import Path
import unittest


ROOT = Path(__file__).parents[1]


class NetbirdOidcSpikeTest(unittest.TestCase):
    def test_spike_keeps_pinned_images_and_embedded_provider_contract(self):
        script = (ROOT / "scripts/netbird-oidc-spike.sh").read_text()
        assert "netbirdio/netbird-server:0.84.0" in script
        assert "netbirdio/dashboard:v2.100.0@sha256:0b06599c1ce9b91448faf3fae682fe66603c67034b2bd093dc66165283d031cd" in script
        assert "server image must remain 0.84.0" in script
        assert "embedded IdP retained" in script
        assert "/api/identity-providers" in script

    def test_spike_never_prints_secret_values(self):
        script = (ROOT / "scripts/netbird-oidc-spike.sh").read_text()
        assert 'printf.*NETBIRD_PAT' not in script
        assert 'printf.*AUTHENTIK_CLIENT_SECRET' not in script
