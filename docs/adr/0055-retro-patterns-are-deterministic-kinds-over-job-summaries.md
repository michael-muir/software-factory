# 0055 · Retro patterns are deterministic kinds over job summaries; an agent only writes the proposals

Status: Accepted · Date: 2026-12-14 · Epic: E28

## Context

E28 has to turn repeated failures into proposed checks or standards. The product owner chose local inputs only, a run on demand with a nudge at the learn stage, and detection by a script followed by an agent. A retro whose patterns depend on an agent's reading couldn't be tested or repeated, and it would cost a session every time it ran. The E13 summary is the one record every finished job leaves. Today, though, it keeps only each gate's verdict, not which checks failed, and only the job's last stop reason.

## Decision

- **A failure has a kind:**
  - `rule:<id>`, for a finding that cites a standards rule;
  - `check:<profile>/<check>`, for a failed gate check;
  - `stop:<stage>`, for a stop for a human.
- **A pattern is a kind seen in at least `retro.min_jobs` distinct jobs** (default 2, at least 2). Findings that cite no rule aren't counted. They are passed to the agent as `unclassified`.
- **The script reads only `work/*.summary.toml` and `docs/specs`.** E13's summary gains `gates[].failed` and a `stops` table.
- **A pattern is proposed** when a spec carries `Retro pattern: \`<kind>\``. That way the files themselves remember what has been proposed, and no state is kept anywhere else.
- **The agent writes the proposal.** The script writes only its skeleton and evidence. Neither changes gates, standards or templates.

## Consequences

- Patterns are reproducible, and can be tested from fixture summaries.
- The learn stage can nudge without spending anything on an agent.
- Kinds are coarse. Two different stops at the same stage group together, and an unruled finding never forms a pattern. Finer kinds need a new ADR.
- Summaries written before E28 count only their rule findings.
