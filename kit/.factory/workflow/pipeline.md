# The full track

A job on the full track goes through nine stages. Each stage is done by the role that owns it, and it passes only when its check, which is code, accepts what the stage committed. People do two things: they approve the spec, and they merge the PR. This page is for the people who run the line. The stage table in `pipeline.py` (`STAGES`) is the source, and a test keeps this page in step with it (ADR 0040).

`pipeline.py run` drives a job through every stage: the plan, then each task's slice to a merged PR, then the learn stage's summary. It stops at each checkpoint and whenever a human is needed.

## The stages

| Stage    | Roles                                                                                                | Skills                                                                                                          | Runs in       | Checkpoint | Passes when                                                                                                                                                                    |
| -------- | ---------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- | ------------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `spec`   | `spec-writer`                                                                                        | `spec-interview`                                                                                                | plan job      | `spec`     | the spec for {epic} is committed in docs/specs, passes docs.py check and has at least one acceptance criterion.                                                                |
| `design` | `architect`                                                                                          | `design-note`                                                                                                   | plan job      | `design`   | the design note for {epic} is committed in docs/design and passes docs.py check, and the task files cover every acceptance criterion of the spec, each naming only the spec's. |
| `test`   | `test-designer`                                                                                      | `tdd-slices`, `lock-tests`                                                                                      | slice job     | none       | the task's lock record is committed with the failing tests, every acceptance criterion of the task is tagged in a locked test, and no code is committed before the lock.       |
| `build`  | `implementer`                                                                                        | `tdd-slices`                                                                                                    | slice job     | none       | a commit follows the lock commit, the worktree is clean, and no locked test has changed.                                                                                       |
| `gate`   | `debugger`, only on a red gate (the driver runs the gate)                                            | `debugging`                                                                                                     | slice job     | none       | the full gate passes on the branch's head commit, from a clean tree.                                                                                                           |
| `review` | `verifier`, `spec-reviewer`, `standards-reviewer`, `security-reviewer`, `perf-reviewer`, `adversary` | `verify-with-evidence`, `spec-review`, `standards-review`, `threat-check`, `perf-budget`, `adversarial-testing` | slice job     | none       | all six review sessions have run, the task's review round is 1, and no blocker or major finding is open.                                                                       |
| `docs`   | `docs-writer`                                                                                        | none                                                                                                            | slice job     | none       | the branch adds an entry under the Unreleased section of CHANGELOG.md, and the full gate still passes on the new head.                                                         |
| `ship`   | `integrator` (the driver checks the body, pushes and opens the PR)                                   | `pull-request-evidence`                                                                                         | slice job     | `merge`    | the PR body passes docs.py check-pr --strict for the branch's commits, the branch is pushed, and the PR is open.                                                               |
| `learn`  | none (the driver writes the summary)                                                                 | none                                                                                                            | main checkout | none       | every task has merged, and the job's summary is written.                                                                                                                       |

**Where each stage runs:**

- **The plan job** is an E16 open job, `<job>-p<k>`, on a branch from `origin/<base_ref>`. It holds the spec, the design note and the task files.
- **A slice job** is an E16 open job per task, `<job>-t<n>-<k>`. The first slice starts from the plan's branch, so its PR carries the plan too. Every later slice starts from `origin/<base_ref>`, fetched after the slice before it has merged.
- **A new segment** (the `<k>`) starts after every wait for a person, because E16's time cap counts waiting.

**What each check reads:** only committed files and history, through `git show`, `git log` and `git diff <base>..HEAD`. A file that's only on disk doesn't count. The gate, review, ship and learn checks also read the job's record: its gate reports, the review sessions that finished, the PR, and which tasks have merged.

## What the driver does itself

Some steps are commands the driver sends on the runner job, not role sessions:

- **Plan commits:** the `spec-writer` and the `architect` have no shell, so after each of their sessions the driver commits whatever they left in the tree (`docs(<epic>): spec from the spec-writer`). A role with a shell commits its own work, and a failed session's files are never committed.
- **The gate:** `gates.python_command` with `.factory/gates/gate.py --json-out <scratch>/gate-<n>.json`. The driver keeps each report in the record. On a red report it sends the `debugger`, with the report as `$FACTORY_GATE_REPORT`, then runs the gate again, up to `pipeline.gate_retries` times. If it's still red, the job stops for a human with the failing checks. A Debugger that needs a relock or a human's decision records an open blocker finding (`state.py finding add <task> --severity blocker "<what>"`) and stops. After each Debugger session, the driver reads the task's findings in the worktree, and a new open blocker stops the job at once, with the findings in the reason and no more retries spent.
- **The review's gate:** the review stage starts, and `check review` passes, only when the driver's newest gate report for the task is a pass, for the head or for a commit whose only later changes are under `.agentic/`, such as the findings commits to the task file. At the end of review, `check review` also accepts files added under `tests/` since that commit: the `adversary`'s attack tests, which the docs stage gates on the new head before the PR. Any other change outside `.agentic/`, a modified, deleted or renamed file, or a new file elsewhere, needs a fresh gate, and the check before each pending reviewer accepts only `.agentic/`. When no reviewer has run yet in the attempt (after a `resume`, say) and the newest report is a pass for an earlier commit on the branch, the driver runs the full gate once more on the head instead of stopping. If that gate is green, the reviews start against it. If it's red, the job stops for a human with the failed checks: review has no Debugger. It also runs that gate when the previous attempt at review ended red, with a red gate in review, or with a `verifier` that failed, gave no verdict or didn't finish, even when the head differs only under `.agentic/`, or the newest report is red (a human may have fixed the code). It does this at most once per attempt, so a head that still differs afterwards stops the job, and a reviewer that changes code mid-review still stops it. The `verifier` is asked to end its reply with `VERDICT: pass` or `VERDICT: fail <checks>`. The driver reads the last such line from the `result` of the session's JSON output, and a fail, or no verdict, stops the job for a human with the Verifier's reason, before any other reviewer runs. It doesn't go back to the gate stage. A session that exits 0 has finished, but it hasn't passed.
- **Findings commits:** the reviewers can't commit, so after each review session the driver commits the task file, if it changed (`chore(<task>): review findings from <role>`). After the sixth, it sets the task's review round to 1 with `state.py task set <task> --round 1`, and commits that too. An open blocker or major finding then stops the job, and the reason lists the findings. Minor ones go on to the PR body.
- **The review sessions' gate report and handoffs:** each review session gets the task's newest gate report as `$FACTORY_GATE_REPORT`. The `verifier` checks that report and doesn't run the gate. The others may run one check with `gate.py --checks <name>`, never the full gate. A role without a shell is told to write its handoff note under these exact headings, in this order: `## Done`, `## Next`, `## Open questions`, then "Don't commit: the driver commits your files. End with your handoff note as your final reply, and stop." The `verifier`'s verdict line still ends its reply, after the handoff note. After such a reviewer's session, the driver reads its reply (the JSON `result`, or the plain output), records it with `state.py handoff <task> --from <role> --body-file <scratch>`, and commits it with the findings (`chore(<task>): review findings and handoff from <role>`). A reply without the three handoff headings adds a warning to the record, and the stage carries on.
- **The docs commit:** the `docs-writer` has no shell, so the driver commits what it changed (`docs(<task>): changelog entry from the docs-writer`), then runs the full gate again on the new head. The ship stage uses that report.
- **Ship:** the `integrator` writes the filled-in PR body to `$FACTORY_PR_BODY`. The driver checks it with `check-pr --strict` for the branch's commits, and a body that fails stops the job before anything is pushed. Then the driver pushes the branch to `factory/<job>-t<n>` and opens the PR through the forge: GitHub's REST API (`gh api repos/<owner>/<repo>/pulls`, never GraphQL), or, for `forge = "git"`, the pushed branch is the PR.
- **Merge:** `run` on a job awaiting a merge asks the forge. GitHub's `merged: true`, or for plain git the pushed head being an ancestor of `origin/<base_ref>`, counts as merged. Until then nothing changes. A PR closed without merging stops the job for a human. Once it has merged, the driver fetches `origin`, and the next task starts from `origin/<base_ref>`.
- **Learn:** after the last merge, the driver writes the summary and marks the job done. It then runs `retro.py scan`; if a failure kind has newly recurred across jobs, it prints `retro: <n> new pattern(s): <kinds>; run retro.py scan` and adds the line to the handoff's `## Next`. A failing scan only adds a warning (E28).

The scratch files (`gate-<n>.json`, `gate-report.json`, `pr-body.md`) live in the runner worktree's own git dir, under `factory-pipeline`, so git never tracks them and the tree stays clean.

## The checkpoints

| Checkpoint | After stage | Passes when                                                                                     |
| ---------- | ----------- | ----------------------------------------------------------------------------------------------- |
| `spec`     | spec        | the product owner runs `pipeline.py approve <job> spec --by <name>`                             |
| `design`   | design      | the product owner runs `pipeline.py approve <job> design --by <name>` (only if it's configured) |
| `merge`    | ship        | a human merges the PR; there is no command for it                                               |

`pipeline.py reject <job> <checkpoint> --by <name> --note TEXT` sends the stage's role again with the note. That is how the spec interview works headless: the Spec Writer puts its questions in the draft, and the answers come back as the note.

## The commands

- `pipeline.py check <job> [<stage>]` runs a stage's check, by default the job's current stage, in the job's worktree. If that worktree has gone, it checks a temporary one, and removes it afterwards. It changes nothing.
- `pipeline.py check <stage> --worktree PATH --epic EPIC [--task TASK] [--base REF] [--gate-report FILE] [--pr-body FILE] [--job JOB]` runs the same check on any checkout, without a job. `--base` defaults to `gates.base_ref`. The slice stages need `--task`. The review, ship and learn stages need `--job`.
- `pipeline.py new <job> --epic <EPIC> (--request-file FILE | --issue N)` creates the job (E18's record) and its pipeline record.
- `pipeline.py run <job>` claims the job's lease, and drives it to the next checkpoint, to a human, or to the end.
- `pipeline.py approve <job> <checkpoint> --by <name>` and `pipeline.py reject ...` record a decision. Approving commits the document's new status line on the plan branch.
- `pipeline.py resume <job> [--note TEXT]` reruns a stage that stopped for a human, and `pipeline.py cancel <job>` cancels the job.
- `pipeline.py adopt <job> --pr REF --by NAME [--branch B] [--head SHA] [--note TEXT]` records a PR opened by hand for the current task, when the ship stage couldn't push or open it. The job must be at the ship stage and not already awaiting a merge. The branch defaults to the one ship would push, and the head to that branch's commit on origin. The job's runner job is closed, the decision is recorded, and the job goes to `awaiting-merge`, so the next `run` watches the PR as if ship had opened it.
- `pipeline.py approve <job> relock --task <id> --by <name> [--files f...]` approves a relock while the job is `needs-human` at a slice stage (ADR 0047). `--files` defaults to the task's locked files whose hashes no longer match on the slice branch. If a test's content must change, commit that on the slice branch first. The next `run` checks that only the approved files' hashes changed, sends `agents.py lock --replace <task> <every locked file, plus the approved ones> --approved-by <name>`, marks the Debugger's blocker findings fixed, commits `test(<task>): relock approved by <name>`, and reruns the stopped stage.
- `pipeline.py status <job> [--json]` prints the job and its pipeline record, and once the job is done, its summary and closing handoff.

Exit codes: 0 done (or the check passed), 1 refused (a check failed, or a checkpoint is waiting), 2 bad input.

## Sessions

Each role runs headless, as `pipeline.agent_command` with its placeholders filled in. The default is Claude Code:

```text
claude -p --agent {role} --output-format json --permission-mode acceptEdits --permission-prompts none --allowedTools {allowed_tools} -- {prompt}
```

Three layers hold a session, outermost first (ADR 0042):

1. **E16's caps** on turns, cost and time.
2. **Claude Code's permissions:**
   - `--agent` loads E12's agent file, whose tools are all the session has.
   - `--permission-mode acceptEdits` approves edits inside the worktree.
   - `--allowedTools` approves the role's own rules, generated from its card. A role with a run scope gets `Bash(<prefix> *)` and `PowerShell(<prefix> *)` for each prefix, and never a bare shell.
   - `--permission-prompts none` denies everything else. It needs Claude Code v2.1.259 or later, and it was checked against v2.1.330.
3. **The E03 hook,** which reads `FACTORY_ROLE` and holds every call to the card and the locked tests.

The cost each session reports (`total_cost_usd` in its JSON output) goes to the runner's ledger with `run.py usage`.

A runner job holds a whole slice, and E16's time cap counts from the job's start. So when the driver sends the first session of a new stage on a runner job that has already run another stage, it restarts the job's time-cap clock with `run.py clock <job>`: each stage gets the whole `runner.job_timeout_minutes`. If the runner refuses, the job record gets a warning and the session is still sent (#107).

## The records

- **The job** is E18's record, `work/<id>.toml`, under `<git-common-dir>/factory/`. Its lease says who may write.
- **The pipeline record** is E18's sidecar `work/<id>.pipeline.toml`. It holds the status, the stage, the tasks and their PRs, the runner jobs, every session sent with its exit code and cost, each gate report, each PR body, and every decision.
- **The summary,** written at the learn stage, is the sidecar `work/<id>.summary.toml`. It holds the job, each stage's times and cost, each gate run's verdict and failed checks (`<profile>/<check>`), each stop for a human, each finding, each PR, the total cost, and the closing handoff's text (`## Done`, `## Next`, `## Open questions`). E28's retro reads it.

Git never tracks any of these.

## Config

The `[pipeline]` section of `.agentic/config.toml`:

| Key             | Default                       | Rule                                                                                  |
| --------------- | ----------------------------- | ------------------------------------------------------------------------------------- |
| `checkpoints`   | `["spec", "merge"]`           | from `spec`, `design` and `merge`, with no repeats; `spec` and `merge` are required   |
| `agent_command` | the Claude Code command above | not empty; `{prompt}` once; `{role}`, `{allowed_tools}` and `{prompt}` as whole items |
| `forge`         | `"github"`                    | `"github"` (REST through `gh api`) or `"git"` (a pushed branch, for tests)            |
| `gate_retries`  | `2`                           | 0 to 5 Debugger sessions on a red gate                                                |

The driver also reads `gates.base_ref`, `gates.python_command` and E18's `jobs.lease_minutes`.
