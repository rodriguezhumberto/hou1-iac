# Contributing to HOU1 Infrastructure

Use the existing roles and public playbooks. Preserve environment guards, task
ordering, recovery formats and controller-side SOPS/age secret handling. Declare
new configuration inputs at their source and keep generated files owned by one
component. See [AGENTS.md](AGENTS.md) for repository rules.

## Environment setup

Use Python 3.12+ and install the pinned tools and Ansible collections explicitly:

```bash
make setup
```

Setup uses `.venv` and `.ansible/collections`. Override `VENV` and
`COLLECTIONS_PATH` to use other locations; checks use the same settings.

## Validation commands

Use the Makefile targets for repository validation:

- `make help`: Display available targets and descriptions.
- `make check`: Run the local validation suite.
- `make test`: Run local tests against fixtures and disposable containers.
- `make syntax`: Validate playbook syntax (`ansible-playbook --syntax-check`).
- `make lint`: Run the configured static checks.

### Optional integration checks

Check commands do not install dependencies or contact managed nodes. Tests may
use Docker and its image registry. Some checks require Nginx, SOPS/age or other
external tools.
Read each test's skip or failure message; a skip does not establish that behavior.
Use `NGINX_BIN` and `COMPOSE_BIN` to select the local configuration validators.
Make includes standard `sbin` paths. Install `dnsmasq-base` for local DNS checks;
`DNSMASQ_BIN` selects another binary. CI installs it and runs the DNS check.
CI also runs the branded-login browser check with its declared browser dependency.
Prometheus and Alertmanager binary checks belong to the companion HOU4 repository.

See [docs/development.md](docs/development.md) for architectural details and execution locations.

## Documentation and evidence

Write for someone maintaining or operating the system without the conversation
that produced the change. Keep current procedures, configuration contracts,
troubleshooting and consequential design decisions with their reasons. Update the
existing guide when behavior changes; avoid parallel explanations and repeated
status summaries. Include the detail needed to perform a task safely, without
recounting the investigation that led to it.

Keep agent plans, work logs, command transcripts and temporary handoffs in the
conversation or ignored local scratch space. If a handoff is needed, keep one
short, replaceable note with the objective, verified facts, unresolved issues and
next step. Move lasting instructions or decisions into their owning guide when
work finishes. Scratch space is not suitable storage for secrets.

### What evidence to keep

Routine local checks belong in CI and the task or PR summary. A separate tracked
report is useful when it supports a meaningful acceptance claim, incident,
release or recovery event, especially a check that is costly to repeat.
Prefer one concise summary per event, with machine-readable receipts where
needed, rather than a narrative file for each command, retry or agent turn.

A retained summary should usually fit on one page and state:

- Date, tested revision(s), environment and the claim being checked.
- Procedure or repeatable entry point, outcome, failures, skips and limitations.
- Cleanup, unresolved issues and references to supporting artifacts.

Keep distinct attempts identifiable; a corrected pass must not erase a failed
attempt. Evidence applies to its recorded revision and environment, not current
host status. Keep reusable procedures in guides and link to them from reports.

Keep raw logs in CI artifacts or private operational storage under that storage's
retention policy. Retain durable, sanitized support for important claims rather
than relying solely on expiring links. Keep private inputs and credentials out of
Git; an ignored path does not protect sensitive material.

### Keeping the collection useful

When consolidating existing material, extract useful instructions and decisions,
check references, then remove redundant notes instead of archiving everything.
Git history preserves removed tracked prose. Preserve required release or incident
records, evidence still supporting a retained claim, and operational receipts,
recovery state and formats consumed by tooling. Removing documentation must not
change runtime retention or recovery behavior.
