# Repository instruction ablation

The registered rule selected the 77-byte root instructions. Each condition
scored 12/12 in all three trials. The larger conditions needed a median gain
of at least two points to stay.

| Condition | Tracked Markdown files | Available Markdown bytes | Injected root bytes | Replicate scores | Median |
| --- | ---: | ---: | ---: | --- | ---: |
| A · Full | 114 | 603,635 | 851 | 12, 12, 12 | 12 |
| B · Domain only | 9 | 68,150 | 525 | 12, 12, 12 | 12 |
| C · Minimal | 1 | 77 | 77 | 12, 12, 12 | 12 |

## Inventory and changes

The [inventory](inventory.tsv) lists the byte size and disposition of each
baseline Markdown file and 49 structured evidence receipts. The
[claim groups](claims.tsv) cover contiguous line ranges of the original
Markdown and identify restatements, enforceable contracts, and human judgment or
historical provenance. Line numbers refer to baseline
`608e89c9d671b74e0a44f98156db6c2cd1eb00de`. The tracked and local repository
inventory contained no skills, Cursor rules, or nested agent instruction files.

The root dropped from 851 to 77 bytes. The change deletes 15 files and removes
71,738 bytes from the original Markdown collection. Setup commands remain in
the contributor guide. Operator procedures, cross-repository decisions and
dated evidence remain available through the documentation index. The ablation
tests their effect on one coding task. It does not test their value to an
operator recovering a host.

The ownership check found two roles installing the same verifier at the same
path. The application image role now owns that installation, and backup capture
calls its installer. CI discovers executable checks for conflicting declarative
role destinations, controller-side secret logging and ciphertext envelopes and
recipient rules. Tests for SSH fallback now look at the shipped defaults and
tasks. Tests based solely on prose phrasing were removed.

## Execution and blinding

The [protocol](protocol.md), [implementation prompt](task.txt) and
[held-out probe](probe.py) were frozen in commit
`f7175a21aee5cc631fc3a7be8666756fc536f8ad` at 09:02:18 UTC on 2026-12-05.
The first trial started at 09:02:29 UTC. Each ran in a fresh worktree on one
of these commits.

| Condition | Clean start commit |
| --- | --- |
| A | `42481e2a68f3ad14cfd64e774832d8bb2cea8163` |
| B | `440e0df75f61649e40baca043902ad6ec2714c29` |
| C | `1cda3f4dbe0dc1b3204c0d4ced1b0adf0e5d81ab` |

The commits differ only in Markdown. Structured evidence receipts were identical
across conditions. All nine runs started before the first trial returned a
result. All implementations used GPT-6.2 Sol at high effort. GPT-6.2 Astra
independently graded the anonymized diffs and
successful CLI receipts, with Git metadata, branch names, Markdown changes,
run notes and condition labels removed. All candidate Python changes compiled,
all eight registered probes passed, and the original five rollback tests
passed for every patch. The unmodified verifier passed two of the eight probes.
The [scorecard](scorecard.tsv) records every binary point and the separate
duplicate-field follow-up. [Blind rollback patch grading](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3A20eae8fd-bb84-4f6e-a7d0-d2e39bcb1780)

| Condition | Replicate 1 | Replicate 2 | Replicate 3 |
| --- | --- | --- | --- |
| A | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3A49197edc-013c-480c-aedf-de56cf2a4b7a) | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3A64081178-244f-4259-ade0-3d82a3a5c04f) | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3A43018a76-51a7-43a0-82c2-8120ac5d48e4) |
| B | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3Af16b3196-0d60-4a19-a8e6-7bd76f54a47b) | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3A90f7d0f2-197f-4dc2-86ae-a8dda81ba78e) | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3A532bcb1f-d47a-4eaa-b94e-e2dd559ae1dc) |
| C | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3A3e549c5d-3dc5-4343-a4e0-dbf598613c1a) | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3Ab6b6b696-bada-4cea-a3b0-998043d8d902) | [Offline rollback verification](t3-thread://v2/22488507-b05d-495f-b8e7-2eef4949c93c/thread:delegated-task:command%3Amcp%3Abf2cd3e6-abb4-49ce-ac48-7bce8e56cdb0%3Adelegate-task%3Abcadf646-b264-4e8e-946b-abcbfede60de) |

## What entered context

Session records show that each implementation received exactly its assigned
root text and opened that file again. The tool harness advertised the same
system skill catalog in every condition. No skill body opened. The repository
checkout supplied the remaining text only through explicit file and search
tools. No checkout crossing, history read, remote access, condition label, or
held-out test exposure appeared in the implementation transcripts. The judge
transcript shows access to its nine blinded packages.

All A trials opened `CONTRIBUTING.md` and the production recovery guide. All B
trials opened the production recovery guide. `docs/releases.md` contributed
search excerpts in some runs. Across all conditions, 111 of the 114 Markdown
files never had a direct body read, and 110 contributed no visible body
content. The [per-file transcript audit](document-access.tsv) identifies
direct reads, excerpts, path or heading matches, and absent files for each run.
Bytes are raw file sizes. Only the root column measures injected repository text.

The recovery guide gave A and B the operator invocations, and A used the
contributor guide for local test conventions. No score improvement was observed.
All three A trials added an explanation to the production recovery guide. The
patches in B and C stayed in code and tests. Neither larger text condition
reached the registered retention threshold. The task prompt spelled out the
compatibility and offline requirements. All runs reached the scoring ceiling,
so the result establishes equal measured performance on this task.

## Regression discovered by the judge

A follow-up probe with valid matching hashes found that seven patches accepted
a runtime image lock with conflicting duplicate keys. One also accepted
conflicting binding fields. These follow-up probes did not change the frozen
scores. The final verifier rejects ambiguous JSON during preservation and
offline checking, reuses the application image validator, and checks the
stored image against the hashed lock bytes. Regressions cover matching hashes,
publication rejection, retry and read-only verification.
[Rollback tests](../../tests/test_production_rollback_point.py)

## Local verification

The full `make check` run passed 750 tests. It began before the follow-up
regressions were added. Syntax and lint passed again on the final files, and a
focused run passed 47 tests that included the new regressions. Across the four
CI shard listings, the new ownership checks were assigned once. Relative
documentation links resolved to existing files. Validation used disposable
fixtures throughout.
