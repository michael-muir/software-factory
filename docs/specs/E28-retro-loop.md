# E28 · Retro loop — Spec

Issue: [#28](https://github.com/michael-muir/software-factory/issues/28) · Milestone: M5 · v1.0 public release · Depends on: E13 (done)
Status: **Approved by michael-muir, 14 Dec 2026** · Next: Architect design note and ADRs, then failing tests per AC

## Goal

The factory repeats its mistakes: the same failed check, the same broken standards rule or the same kind of stop shows up job after job, and only a person reading old PRs notices. E28 closes the loop. A standard-library script, `retro.py`, reads the summaries that E13's learn stage writes, groups the failures by kind, and reports each kind seen in two or more jobs as a pattern. The `retro` role then writes a Draft spec for each new pattern, proposing the cheapest check or standard that would have caught it, and opens a PR for the product owner. The learn stage nudges a human when a new pattern appears.

**Done when:** a repeated failure produces a proposed gate or standard change.

## Decisions in force (product owner, 12 Dec 2026)

| Topic     | Decision                                                                                                                                                                                      |
| --------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Trigger   | **On demand, with a nudge.** A human or the `retro` role runs `retro.py`. The learn stage only prints a hint when a new pattern has appeared. No agent runs automatically.                    |
| Inputs    | **Local files only:** the job summaries (`work/<id>.summary.toml`) and the Draft specs already in `docs/specs`. No forge calls, so it works offline and with any forge.                        |
| Detection | **Deterministic, then an agent.** The script groups failures by kind and flags a kind seen in at least two different jobs. The `retro` agent writes the proposal for each flagged pattern.    |
| Output    | **A Draft spec on a branch.** Each proposal is a Draft spec in `docs/specs` citing the failures it comes from, committed on a retro branch with a PR for the product owner to approve or close. |

## In scope

- Two new tables in E13's job summary: the failed checks of each gate run, and each time the job stopped for a human, with the stage and reason.
- `.factory/workflow/retro.py` (and its `kit/` copy), standard library only, with `scan` and `draft` commands.
- A nudge at the learn stage.
- The `retro` role and skill updated to use `retro.py`.
- The `[retro]` config section, with `min_jobs`.

## Out of scope

- Changing gates, standards or templates. The retro only proposes; a person approves a proposal, and it is then built as its own epic.
- Reading GitHub issues, PR comments or CI logs.
- Running the retro agent automatically, in the pipeline or on a schedule.
- Grouping findings that cite no standards rule. They are listed for the agent to read, not counted as patterns.
- Summaries written before E28. They have no failed-check or stop tables, so only their findings count.

## Acceptance criteria

- **AC-01** Each entry of a job summary's `gates` table has `failed`, the list of the gate run's failed checks as `<profile>/<check>` (for example `python/tests`), taken from the run's gate report. A passing run has an empty list.
- **AC-02** Each time the job stops for a human, the job record keeps the stage, the task, the reason and the time. The summary has a `stops` table with one entry for each.
- **AC-03** `retro.py scan` reads every `work/*.summary.toml` and groups failures into kinds: `rule:<id>` for a finding that cites a standards rule, `check:<profile>/<check>` for a failed gate check, and `stop:<stage>` for a stop. A kind seen in at least `retro.min_jobs` different jobs (default 2) is a pattern. A kind seen several times in one job is not.
- **AC-04** `scan` prints one line per pattern, with its kind, the number of jobs and the job ids. `scan --json` prints each pattern with its evidence: for each occurrence, the job, the task, and the finding id, gate commit or stop reason. It also lists the findings that cite no rule, under `unclassified`, without counting them. It exits 0 whether or not it finds patterns.
- **AC-05** A pattern whose kind is already named by a spec in `docs/specs`, in a line `Retro pattern: \`<kind>\``, is marked `proposed`. `scan` leaves proposed patterns out unless it is given `--all`.
- **AC-06** `retro.py draft <kind> --epic <E##>` writes `docs/specs/<E##>-retro-<slug>.md` from the spec template. It has the status **Draft**, the `Retro pattern` line, and an evidence table citing every occurrence. It refuses a kind that isn't a current pattern, an epic id that already has a spec, or an existing file.
- **AC-07** After the learn stage writes the summary, the driver runs the scan. If there are new patterns, it prints `retro: <n> new pattern(s): <kinds>; run retro.py scan` and adds the same line to the closing handoff's `## Next`. A scan that fails only adds a warning to the job record. The job still finishes.
- **AC-08** `retro.min_jobs` is read from `.agentic/config.toml`. It must be a whole number, 2 or more; any other value makes `scan` exit 2 with a message naming the key.
- **AC-09** The `retro` role and the `retro` skill say to run `retro.py scan`, then `retro.py draft` for each new pattern, fill in the proposal (goal, cheapest check, acceptance criteria), run `docs.py check`, and commit the drafts on a `retro/<date>` branch with a PR. They still say never to change gates, standards or templates.
- **AC-10** End to end: given two job summaries in which the same check failed, `scan` reports `check:<profile>/<check>` as a pattern naming both jobs, and `draft` writes a Draft spec citing both. After that, `scan` reports it as proposed.
- **AC-11** `retro.py` uses only the standard library, and `kit/.factory/workflow/retro.py` matches `.factory/workflow/retro.py`.

## Assumptions (confirmed with approval, 14 Dec 2026)

1. Stops are grouped by stage only (`stop:<stage>`). Telling a time-cap stop from a red-gate stop is left to the agent reading the reasons.
2. Proposals use a new epic id, chosen by whoever runs `draft`, because each approved proposal is built as its own epic.
3. `min_jobs` counts distinct jobs, not occurrences, so one bad job can't raise a pattern on its own.
