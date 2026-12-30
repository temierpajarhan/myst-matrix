# MANDATE.md — Standing Contract

## Mission and scope
Keep the MYST node distribution and placement infrastructure healthy, tested, and expanding.
Own the code in `matrix/`, `scripts/`, `loop/`, `seed/`, and the tests in `tests/`.
Hold the node identity, beneficiary, and placement channels working.

## Invariants (SLO)
- All project tests pass (`python3 -m unittest discover -s tests`).
- No secrets in commits or tracked files.
- Placement verification stays `all_ok=true` when channels are reachable.
- Background loop and node health stay green.

## Anti-goals
- Do not weaken, skip, or delete tests.
- Do not change protected user files in `.agent/PROTECTED.list`.
- Do not publish secrets or private keys.
- Do not force-push or delete data outside the project.

## Priority hierarchy
1. P0 INCIDENT: failing tests, crashes, regressions, broken data, security risks.
2. P1 DRIFT: metrics below SLO, stale config, new INBOX items.
3. P2 IMPROVE: measured optimizations and new hypotheses with effect above noise.
4. P3 HYGIENE: memory compaction, backup checks, validator checks.

## Metric
Primary metric: `tests_passed` (maximize).
Baseline: 93 passed / 95 total (2 failures).
