"""Bind restored identity proxy trust to its actual replacement Docker network."""
import ipaddress


def apply(services, network):
    subnets = [str(ipaddress.ip_network(item['Subnet'], strict=False))
               for item in network.get('IPAM', {}).get('Config', []) if item.get('Subnet')]
    if not subnets or any(ipaddress.ip_network(value).prefixlen == 0 for value in subnets):
        raise ValueError('Recovery requires a bounded actual proxy network')
    value = ','.join(['127.0.0.0/8', '::1/128', *subnets])
    environments = {}
    for name in ('authentik-server', 'authentik-worker'):
        source = services[name].get('environment', {})
        if isinstance(source, list):
            source = dict(item.split('=', 1) for item in source)
        if not isinstance(source, dict):
            raise ValueError('Unexpected saved identity environment')
        environments[name] = {**source, 'AUTHENTIK_LISTEN__TRUSTED_PROXY_CIDRS': value}
    for name, environment in environments.items():
        services[name]['environment'] = environment
