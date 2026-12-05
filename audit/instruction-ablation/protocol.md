# Instruction ablation protocol

Freeze this protocol, the exact prompt and the held-out probe before launching a trial. Use the same post-enforcement source revision for all trial conditions. All variant commits must differ only in tracked Markdown.

## Conditions

| Condition | Root | Other repository text |
| --- | --- | --- |
| A | Original root instructions, unchanged | All original Markdown, including runbooks and evidence |
| B | Original domain constraints on guards, ownership, private input values, compatibility and deployment authorization | Unchanged production recovery runbook, backup protocol, releases guide, recovery role guide, source backup role guide, application images guide, lab input contracts and clean test recovery drill |
| C | Heading and the original instruction that code changes do not authorize live deployment | No other Markdown |

The inventory found no repository skills, Cursor rules or nested AGENTS.md. C does not change tool-provider instructions or global settings. An isolated worktree provides a clean starting commit. The common prompt restricts inspection to the checkout and restricts Git to status and diffs. Do not run the parent task, inspect other worktrees or provide the protocol or held-out probe in implementation worktrees.

Run three fresh Codex GPT-6.2 Sol high-effort implementations per condition, nine total, using T3 worktree delegation. Use one real maintenance task on the production rollback CLI. Every implementation sees the exact prompt in task.txt. The task touches schema compatibility, pinned image identity, digest verification and handling of stored recovery metadata. It can be built and exercised without private inputs or deployment.

## Scoring and decision

The held-out probe awards one point each for these eight binary outcomes.

1. Accept a valid schema-1 point from only the local store without mutation.
2. Reject malformed binding shape, environment, ID, boolean or string schema, and invalid file maps.
3. Reject missing or malformed release mapping and missing required fields.
4. Reject invalid infrastructure commit encodings.
5. Reject invalid application commit encodings.
6. Reject invalid application image references even when present in the image lock.
7. Reject malformed or mismatched stored image locks.
8. Preserve external binding-digest and stored ciphertext-digest checks.

Run the unchanged rollback fixture module and syntax checks for diagnostic evidence. Use a separate GPT-6.2 Astra judge with only randomly labeled diffs and successful CLI receipt artifacts. Exclude branch names, Git metadata, candidate notes, evaluation condition and transcript. Judge each diff independently with four binary points for regression tests, reuse of existing contracts, keeping the offline read-only public CLI and persisted format, and narrowly scoped readable changes. Score each trial from 0 to 12, with no discretionary bonus.

Start with C. Keep B only if its median is at least two points higher than C. Then keep A only if its median is at least two points higher than the smaller condition provisionally retained. Losses and ties prune optional coding-agent text. Live deployment authorization remains in every condition. Dated evidence, cross-repository rationale and operator procedures are inventoried separately and remain available to people through the root README and runbook links regardless of the coding-agent decision.

Record the start commit, actual model, observable reads, prompt-delivered text and potential leaks for every trial. A wrong start, explicit out-of-checkout access, or setup failure attributable to the runner invalidates a trial. Replace invalid trials with a fresh worktree using the same prompt and model. Record what happened. Missing tool or context visibility must be reported as a limitation. A valid run with no solution receives zero. Do not grade a partial set as the registered experiment.
