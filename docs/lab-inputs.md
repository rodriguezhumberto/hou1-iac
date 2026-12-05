# Lab input contracts

Optional `authentik_test_seed_source` ciphertext is fingerprinted when declared.
Only the explicit test-only `rehearsal-identities.yml` playbook decrypts it.

Version 2 of the [managed workflow](deployment-workflow.md) checks the release,
identity and backup inputs before managed-host commands. Version 1 retains its
original checks for compatibility. Use version 2 for new runs.
The controller needs Git, SOPS, age and OpenSSH, plus the tools from `make setup`.

## Sources and ownership

| Input | Owner |
| --- | --- |
| Component defaults | Each repository's role defaults; do not copy them into new inventories |
| Host groups, topology and deployment choices | Private inventory and its group/host variables |
| Explicit deployment overrides | Ordered private extra-variable files |
| Application image and revision | CI `image-release.json`; the workflow derives its selection from this receipt |
| Source bundle, branch ref and authorization module | Workflow `release`; effective source inputs must match |
| Identity names and client/group identifiers | Existing scoped SOPS bundle; never move names into tracked examples |
| Credentials and age identities | Existing scoped private files; the workflow does not create or rotate them |
| Optional backup matrix `recovery_identity` | Controller-only offline age key; the drill fingerprints it and checks HOU1's recipient before capture |

Preserve Ansible precedence. Existing copied inventory values remain explicit
overrides until reviewed; deleting them automatically could change deployment.
Use [maintained inventory generation and handoff](lab-inventory.md) for new snapshots.
The old private assembler must not overwrite reviewed inputs.

## Checks

Use a standalone source bundle and matching CI receipt. Keep capability
files operator-owned and mode `0600`. Add files accessed through custom
lookups to the host's private `capabilities` list for drift detection.

See [release and identity validation](../scripts/lab_contracts.py) for the
accepted source role-map and optional runtime contract. Registry authorization,
DNS-provider access, Google callbacks and service restore require separate
acceptance.

Run the checks without contacting either VM:

```bash
.venv/bin/python scripts/deploy-lab.py --config /private/lab/workflow.json --phase inputs
```

Version 2 also runs them during `preflight`, `reconcile` and `verify`. Decrypted
names stay in memory; private receipts contain hashes and step results.
