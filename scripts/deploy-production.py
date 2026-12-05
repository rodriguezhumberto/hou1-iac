"""Select the current production application inputs and run the HOU1 playbook."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
POINTER_NAME = 'production-application-inputs-active'
RUNTIME_FIELDS = (
    'public_hcaptcha_site_key', 'hcaptcha_secret_key',
    'VAPID_PUBLIC_KEY', 'VAPID_PRIVATE_KEY', 'VAPID_SUBJECT',
    'STAFF_PASSWORD', 'STAFF_SESSION_SECRET',
)
OIDC_FIELDS = ('staff_oidc_issuer', 'staff_oidc_client_id', 'staff_oidc_client_secret')


class InputError(Exception):
    """A validation error safe to display without disclosing private inputs."""


def read_private_file(path, label):
    if not path.is_absolute():
        raise InputError(f'{label} must use an absolute path.')
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise InputError(f'{label} must be an operator-owned private regular file.')
            return source.read()
    except (OSError, ValueError):
        raise InputError(f'{label} is missing or unreadable.') from None


def current_bundle():
    state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
    pointer = read_private_file(state / POINTER_NAME, 'Current production input pointer')
    try:
        paths = pointer.decode('utf-8').splitlines()
    except UnicodeError:
        paths = []
    if len(paths) != 1 or not Path(paths[0]).is_absolute():
        raise InputError('Current production input pointer must contain one absolute bundle path.')
    return Path(paths[0])


def production_inputs(ciphertext, env, mode):
    decrypted = subprocess.run(
        ['sops', '--decrypt', '--input-type', 'json', '--output-type', 'json', '/dev/stdin'],
        input=ciphertext, capture_output=True, env=env, timeout=30,
    )
    if decrypted.returncode:
        raise InputError('Could not decrypt and authenticate the selected SOPS JSON bundle.')
    try:
        values = json.loads(decrypted.stdout)
    except (UnicodeError, ValueError):
        raise InputError('Decrypted production inputs must be a JSON object.') from None
    if not isinstance(values, dict):
        raise InputError('Decrypted production inputs must be a JSON object.')
    if (values.get('cms_environment') != 'production' or values.get('deploy_environment') != 'prod'
            or values.get('authentik_environment', 'prod') != 'prod'
            or values.get('node_bootstrap', False) is not False
            or values.get('webstack_bootstrap_ingress_only', False) is not False):
        raise InputError('Selected inputs must declare established production.')
    reserved = {'groups', 'group_names', 'hostvars', 'inventory_hostname', 'inventory_hostname_short',
                'target_hosts', 'hou1_production_deployment_mode'}
    if reserved.intersection(values) or any(name.startswith('ansible_') for name in values):
        raise InputError('Bundle contains deployment controls. Select the target and mode at invocation.')
    if (type(values.get('care_enabled')) is not bool or type(values.get('care_public_availability')) is not bool
            or values['care_public_availability'] and not values['care_enabled']):
        raise InputError('Bundle must declare consistent boolean care and public availability settings.')
    revision = values.get('application_image_revision')
    image = values.get('application_image_reference')
    if (not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}', revision)
            or values.get('deploy_ref') != revision or not isinstance(image, str)
            or not re.fullmatch(r'ghcr\.io/[^\s@]+@sha256:[a-f0-9]{64}', image)):
        raise InputError('Bundle must declare an immutable image digest and matching source revisions.')
    if mode == 'reconcile':
        validate_runtime_inputs(values)
    return values


def validate_runtime_inputs(values):
    invalid = [field for field in RUNTIME_FIELDS if not isinstance(values.get(field), str)]
    if values['care_enabled'] or values.get('staff_oidc_issuer', '') != '':
        invalid.extend(field for field in OIDC_FIELDS
                       if not isinstance(values.get(field), str) or not values[field].strip())
    if invalid:
        raise InputError('Bundle must supply runtime settings for reconcile: ' + ', '.join(invalid) + '.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('reconcile', 'image-only'), required=True)
    parser.add_argument('--inventory', type=Path, help='private production Ansible inventory')
    parser.add_argument('--input-age-key', type=Path, help='bundle identity if different from SOPS_AGE_KEY_FILE')
    parser.add_argument('--rollback-inputs', type=Path, help='explicit retained SOPS JSON input snapshot')
    parser.add_argument('--scope', choices=('deploy', 'webstack', 'host'), default='deploy',
                        help='select the deploy tag, webstack tag or full host reconciliation (default: deploy)')
    parser.add_argument('--check-inputs', action='store_true', help='validate selected inputs locally and exit')
    args = parser.parse_args()
    if not args.check_inputs and not args.inventory:
        parser.error('--inventory is required for deployment')
    try:
        bundle = args.rollback_inputs or current_bundle()
        ciphertext = read_private_file(bundle, 'Selected production input bundle')
        decryption_env = os.environ.copy()
        if args.input_age_key:
            if not args.input_age_key.is_absolute():
                raise InputError('Input age identity must use an absolute path.')
            decryption_env['SOPS_AGE_KEY_FILE'] = str(args.input_age_key)
        values = production_inputs(ciphertext, decryption_env, args.mode)
        selection = 'rollback' if args.rollback_inputs else 'current'
        print(f'Validated {selection} production inputs for {args.mode}. '
              f'Bundle SHA-256 {hashlib.sha256(ciphertext).hexdigest()}.', flush=True)
        if args.check_inputs:
            return 0

        # The production wrapper holds no capture lock. Admission acquires its own.
        values.update(
            target_hosts='prod_hou1',
            hou1_production_deployment_mode=args.mode,
            webstack_preserve_runtime_environment=args.mode == 'image-only',
            identity_admission_capture_admitted=False,
        )
        env = {**os.environ, 'ANSIBLE_HOST_KEY_CHECKING': 'True', 'ANSIBLE_HOST_PATTERN_MISMATCH': 'error'}
        env.setdefault('ANSIBLE_CONFIG', str(ROOT / 'ansible/ansible.cfg'))
        with tempfile.TemporaryDirectory(prefix='hou1-production-') as temporary:
            extra_vars = Path(temporary) / 'inputs.json'
            extra_vars.touch(mode=0o600)
            extra_vars.write_text(json.dumps(values), encoding='utf-8')
            command = [
                'ansible-playbook', '-i', str(args.inventory.resolve()),
                str(ROOT / 'ansible/playbooks/hou1.yml'), '--limit', 'prod_hou1', '-e', f'@{extra_vars}',
            ]
            if args.scope != 'host':
                command.extend(['--tags', args.scope])
            return subprocess.run(command, env=env).returncode
    except InputError as exc:
        parser.exit(1, f'{exc}\n')
    except (OSError, subprocess.TimeoutExpired):
        parser.exit(1, 'Could not complete local decryption or start the deployment. Check controller tools.\n')


if __name__ == '__main__':
    raise SystemExit(main())
