# Working in this repository

- Follow [CONTRIBUTING.md](CONTRIBUTING.md) and use existing public entry points.
- Preserve environment guards, task ordering, rollback protections and secret handling.
- Give each new generated file one owner; document configuration inputs and sources.
- Keep application names, actual deployment domains and application-specific repository names in private inputs; use neutral placeholders in new tracked code, examples and documentation.
- Preserve public variables, installed paths and recovery formats during refactoring.
- Run relevant local checks. Add tests for changed behavior, including removals.
- Code changes do not authorize live deployment.
- Write tracked docs for maintainers and operators; follow the documentation policy in [CONTRIBUTING.md](CONTRIBUTING.md#documentation-and-evidence).
- Update existing guides when behavior changes. Keep agent plans, work logs and temporary handoffs out of tracked docs; record consequential decisions with brief reasons.
- Retain concise evidence for meaningful acceptance claims, incidents, releases and recovery events. Put routine check results in the task or PR summary; preserve required operational receipts and recovery state.
- Do not add approval requirements or delegation rules without a task requirement.
