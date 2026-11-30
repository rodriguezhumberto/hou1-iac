"""Replacement networks must replace stale proxy CIDRs without weakening trust."""
import copy
import importlib.util
import unittest

from helpers import ROLES

SPEC = importlib.util.spec_from_file_location('recovery_trust', ROLES / 'recovery_drill/files/proxy_trust.py')
trust = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trust)


class RecoveryProxyTrustTest(unittest.TestCase):
    def services(self):
        return {'authentik-server': {'environment': {'KEEP': 'fixture',
                 'AUTHENTIK_LISTEN__TRUSTED_PROXY_CIDRS': '192.0.2.0/24'}},
                'authentik-worker': {'environment': ['KEEP=fixture=value']}}

    def test_actual_replacement_subnets_replace_saved_trust_and_preserve_other_inputs(self):
        services = self.services()
        trust.apply(services, {'IPAM': {'Config': [{'Subnet': '172.31.90.0/24'}, {'Subnet': 'fd00:90::/64'}]}})
        for service in services.values():
            self.assertEqual(service['environment']['AUTHENTIK_LISTEN__TRUSTED_PROXY_CIDRS'],
                             '127.0.0.0/8,::1/128,172.31.90.0/24,fd00:90::/64')
        self.assertEqual(services['authentik-server']['environment']['KEEP'], 'fixture')
        self.assertEqual(services['authentik-worker']['environment']['KEEP'], 'fixture=value')

    def test_missing_or_universal_network_refuses_before_changing_environments(self):
        for network in ({}, {'IPAM': {'Config': []}}, {'IPAM': {'Config': [{'Subnet': '0.0.0.0/0'}]}},
                        {'IPAM': {'Config': [{'Subnet': '::/0'}]}}):
            services = self.services()
            before = copy.deepcopy(services)
            with self.subTest(network=network), self.assertRaises(ValueError):
                trust.apply(services, network)
            self.assertEqual(services, before)
