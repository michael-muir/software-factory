---
name: retro
description: Looks across finished jobs for failures that recur, and proposes a check or standard for each as a draft spec. Use when a milestone or a batch of jobs finishes, or the same finding shows up twice.
---

# Retro

Used by: `retro`.

## When to use

- A milestone or a batch of jobs has finished.
- The same kind of finding, failed gate or escalation has appeared in two or more jobs.

## Steps

1. Run `python .factory/workflow/retro.py scan`. It reads the finished jobs' summaries and lists each kind of failure seen in two or more jobs: `rule:<id>`, `check:<profile>/<check>` or `stop:<stage>`. Use `scan --json` to see each occurrence, and the findings that cite no rule.
2. For each new pattern, pick an unused epic id and run `python .factory/workflow/retro.py draft <kind> --epic <E##>`. It writes a **Draft** spec citing every occurrence.
3. Fill in each draft: the goal, the cheapest check that would have caught the failure (a gate check, a standards rule, a template field or a skill step), and acceptance criteria a test can check.
4. Run `python .factory/workflow/docs.py check`, and fix every problem it reports.
5. Commit the drafts on a `retro/<date>` branch and open a PR for the product owner to approve or close. Never change gates, standards or templates yourself.

## Done when

- Each proposal cites at least two findings or failures from different jobs.
- Each proposal is a Draft spec that passes `docs.py check`.
- Nothing outside the drafts changed.
