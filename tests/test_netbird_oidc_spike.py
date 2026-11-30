from pathlib import Path
import unittest


ROOT = Path(__file__).parents[1]


class NetbirdOidcSpikeTest(unittest.TestCase):
    def test_spike_keeps_pinned_images_and_embedded_provider_contract(self):
        script = (ROOT / "scripts/netbird-oidc-spike.sh").read_text()
        docs = (ROOT / "docs/netbird-authentik-compatibility.md").read_text()
        assert "netbirdio/netbird-server:0.82.0" in script
        assert "netbirdio/dashboard:v2.99.0@sha256:8005cb3bfbb1433de117af5070b27b175f10730f8acb548e398ab6d20cddf9f4" in script
        assert "server image must remain 0.82.0" in script
        assert "embedded IdP retained" in script
        assert "/api/identity-providers" in script
        assert "PKCE" in docs
        assert "gRPC" in docs and "WebSocket" in docs
        assert "No NetBird upgrade is approved" in docs

    def test_spike_never_prints_secret_values(self):
        script = (ROOT / "scripts/netbird-oidc-spike.sh").read_text()
        assert 'printf.*NETBIRD_PAT' not in script
        assert 'printf.*AUTHENTIK_CLIENT_SECRET' not in script
