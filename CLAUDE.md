# CLAUDE.md

`gainproof` is a Python library that answers one question: did a change to an agent or policy cause better outcomes, and how sure are we? `SPEC.md` is the source of truth. Read it before any task.

## Commands

- Install: `uv sync --all-extras`
- Everything CI runs: `uv run poe check` (ruff, mypy strict, import-linter, fast tests)
- Statistical tests: `uv run pytest -m stats`
- Always uv. Never pip, poetry or conda.

## Hard rules

1. **The core knows no domain.** Nothing under `src/gainproof/` may import from `adapters/` or `examples/`, or mention freight, credit, clicks or any other domain. import-linter enforces the imports.
2. **Use logged propensities only.** Never estimate, recompute or default a missing propensity. Reject a record that lacks the chosen action's propensity. A record with only that one is accepted only when it is marked partial (SPEC section 3).
3. **Refuse rather than guess.** When a check in SPEC section 5 fails, return `INCONCLUSIVE` with the reason and the number that failed. Never return a bare estimate.
4. **History is append-only.** No update or delete path for decisions, outcomes, plans or verdicts.
5. **Tests decide, and you do not move them.** Never loosen a threshold, change a seed, shrink a replication count, skip a test or add a retry to get to green. If a threshold looks wrong, stop and show the evidence.
6. **No new runtime dependency** beyond numpy, scipy, scikit-learn and pydantic without asking.
7. **No invented results.** Every number in the README or notes comes from a command in the repo, and the command is written next to it.

## Style

- Python 3.11+, full type hints, frozen pydantic models for records and vectorized numpy for estimators.
- Each estimator's docstring states the formula, the assumptions and when it fails.
- Randomness comes in as a `numpy.random.Generator` argument. No global seeds.
- Prefer deleting code to adding options. No feature that SPEC does not ask for.
- No em dashes in docs.

## Writing

One note per milestone at `docs/notes/M<n>.md`, up to about 800 words: the problem with a small worked example, what was built, one tradeoff, how it fails, and three interview questions with strong answers. No other planning or status documents.
