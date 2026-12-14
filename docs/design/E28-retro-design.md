# E28 · Retro loop design note

Spec: [E28 spec](../specs/E28-retro-loop.md) · Issue: [#28](https://github.com/michael-muir/software-factory/issues/28)
Status: **Accepted by michael-muir, 14 Dec 2026** · ADRs: [0055](../adr/0055-retro-patterns-are-deterministic-kinds-over-job-summaries.md)

## Summary

The retro has two halves (ADR 0055):

- **Finding patterns is a script.** `.factory/workflow/retro.py` reads the E13 job summaries and the specs, and nothing else. It turns each failure into a kind: `rule:<id>`, `check:<profile>/<check>` or `stop:<stage>`. A kind seen in at least `retro.min_jobs` different jobs is a pattern. The same inputs always give the same patterns.
- **Writing proposals is the `retro` agent's job.** For each new pattern, `retro.py draft` writes the skeleton of a Draft spec with the evidence. The agent fills in the goal, the cheapest check and the acceptance criteria.

`pipeline.py` gives the script what it needs:

- Each `gates` entry in the summary gets `failed`, read from that gate's stored report.
- Each `_stop` appends `{stage, task, reason, at}` to a new `stops` table in the record, which the summary copies.
- After writing the summary, the learn stage imports `retro.py` by path (as it does `jobs.py`) and calls `scan`. If there are new patterns, it prints the nudge and adds it to the handoff's `## Next`. Any exception only adds a warning.

A pattern is **proposed** once a spec in `docs/specs` names its kind in a line `Retro pattern: \`<kind>\``.

## Source layout

```text
.factory/workflow/retro.py        # scan, draft, load_settings; standard library only
kit/.factory/workflow/retro.py    # the installed copy
.factory/workflow/pipeline.py     # gates.failed, the stops table, the learn-stage nudge
.factory/agents/core/retro.md     # the role: scan, draft, fill in, check, branch and PR
.claude/skills/retro/SKILL.md     # the skill (and its kit and adapter copies)
```

`retro.py` API, for tests and for `pipeline.py`:

- `scan(root) -> Report`, with `patterns` and `unclassified`.
- `Pattern(kind, jobs, evidence, proposed)`.
- `draft(root, kind, epic) -> Path`.
- `load_settings(root) -> Settings(min_jobs)`.
- `main(argv)`.

## Test seams

- **Summaries are plain TOML.** Tests write `work/<id>.summary.toml` files straight into a temporary repo's factory folder and call `retro.scan` and `retro.main` in-process. No job needs driving.
- **AC-01 and AC-02** reuse E13's driven-run helpers (`tests/_pipeline_slices.py`): a slice whose first gate is red, then a stop, then the summary after the learn stage.
- **AC-07** drives two jobs whose summaries share a failed check, then reads the learn stage's printed line and the summary's handoff. A broken `retro.py` (monkeypatched to raise) must only add a warning.
- **AC-09** reads the role and skill text, as E09 and E10's tests do.
- **AC-11** follows E08's standard-library test: it parses the imports with `ast`, and checks that the `kit/` copy is byte-equal.

## Vertical slices

| Task | Slice                                                                            | ACs                             |
| ---- | -------------------------------------------------------------------------------- | ------------------------------- |
| T1   | The summary records failed checks and stops                                      | AC-01, AC-02                    |
| T2   | `retro.py scan`: kinds, patterns, proposed, config, standard library and kit copy | AC-03, AC-04, AC-05, AC-08, AC-11 |
| T3   | `retro.py draft`, the learn-stage nudge, the role and skill, end to end           | AC-06, AC-07, AC-09, AC-10      |

## Risks

- **Old summaries have no `failed` or `stops`.** `scan` treats a missing table as empty. Only their rule findings count.
- **A stop reason is free text.** Grouping only by stage keeps the kinds stable. The agent reads the reasons.
- **The nudge must never fail a finished job.** It runs after the summary is written, and catches every exception.
- **Slugs and epic ids come from the person running `draft`.** `draft` refuses an id that already has a spec, and an existing file, so a proposal never overwrites anything.
