# SPEC: gainproof v0.1

The package and import name is `gainproof`. The repository is still called `counterproof`, a name another author already holds on PyPI. The idea was first called Hindsight, but that name and its Python import belong to an existing agent-memory package.

## 1. Purpose

Agents now change their own prompts, skills, memory and policies. Before/after dashboards cannot say whether a change helped: the task mix moves, graders drift, and agents learn to please the grader. `gainproof` takes logged decisions and outcomes and returns a verdict with evidence, or says plainly that the evidence is not good enough.

**Done means** two unrelated domains use the library with no change to the core, and every statistical claim is backed by a test with a known right answer.

**Not in v0.1:** a server, a UI, a hosted service, LLM API calls, tracing, estimated propensities, sequential decisions within an episode, ranked lists (slates), and interference between units.

## 2. What a host project does

```python
log.decision(DecisionRecord(...))       # at decision time
log.outcome(OutcomeEvent(...))          # whenever the outcome arrives
verdict = judge.evaluate(plan)          # offline, against a registered plan
gate.advance(candidate_id)              # propose, offline, canary, ramp, promote or roll back
```

The host owns its agent and its traffic. The library never deploys anything itself: the gate calls a small `Deployer` protocol that the host implements (`set_share`, `rollback`).

## 3. Records

**DecisionRecord:** `record_id`, `domain`, `unit_id` (who or what is randomized or repeated), `task_id` (optional, for paired runs), `decided_at`, `context`, `options`, `action`, `propensities` (probability of every option, not just the chosen one), `policy_version`, `assignment` (optional), `partial` (default false), `confidence` (optional).

**Assignment record:** the `assignment` field of a decision: `experiment_id`, `stage`, the candidate's planned traffic share and which splitter was used (`gainproof` or the host's own). The arm is the decision's `policy_version`.

**Partial records:** a source that logs only the chosen action's propensity may set `partial`. The record then holds that one probability. A partial record may leave `unit_id` empty if the source has none. It is then its own cluster, and the verdict says intervals cannot be clustered by user.

Reject a record when:
- any propensity is outside [0, 1]
- the record is not partial and an option has no propensity, or the propensities do not sum to 1 within 1e-6
- the chosen action is not in the options, or has propensity 0
- `policy_version` is missing

**OutcomeEvent:** `record_id`, `metric`, `value`, `observed_at`, `source` (`human`, `grader` or `system`), `grader_version` (required for graders). Outcomes arrive late, so they are separate events. A correction is a new event, never an overwrite. Among events that match the plan's source and grader version, the one with the highest sequence number at the data cutoff counts. An outcome counts for a decision only if `observed_at` falls inside the outcome window that starts at `decided_at`.

**Store:** a `DecisionLog` protocol with a SQLite implementation. Database triggers block UPDATE and DELETE.

**Time:** the store stamps every row with `recorded_at` and an increasing sequence number. Callers cannot set either. `as_of` reads and verdict data cutoffs use the sequence number, so an old verdict can be reproduced exactly and a backdated event cannot change it. `decided_at` and `observed_at` are used only for outcome windows. An outcome window is closed when it ends at or before the `recorded_at` of the row at the cutoff, never according to the clock at the time of a rerun.

## 4. Evidence and estimators

The judge uses the strongest evidence available and never blends types.

| Evidence | When | Estimator |
| --- | --- | --- |
| Paired | Both versions ran the same tasks | Mean of within-task differences |
| Randomized | Traffic was split at random, with an assignment record on every decision | Difference in means |
| Logged | Only the old policy ran | IPW, self-normalized IPW, doubly robust |

Rules for all of them:
- **Estimate the difference** from the current policy directly. Do not compare two separate intervals.
- **Cluster standard errors by `unit_id`.**
- **Doubly robust:** cross-fit the reward model with folds split by unit, and use this per-record term, where `w = p_new(a|x) / p_old(a|x)` and `q` is the reward model:
  `sum over options of (p_new - p_old) * q(x, option) + (w - 1) * (r - q(x, a))`
  This form gives exactly zero when the two policies are identical.
- Doubly robust is the default for logged evidence. Report IPW and self-normalized IPW beside it.

**The new policy.** For logged evidence, the candidate is a function from `(context, options)` to an exact probability for every option. Its output must pass the same range and sum-to-1 rules as logged propensities. It must not be trained or tuned on the records that evaluate it: the plan stores its training cutoff as a sequence number, and the judge evaluates it only on decisions recorded after that. The probabilities used are saved with the verdict.

**Randomized evidence.** A version label is never proof of randomization. `gainproof` ships a splitter: a stable hash of `experiment_id` and `unit_id` gives a number in [0, 1), and the unit gets the candidate if that number is below the candidate's share. The judge recomputes every assignment and refuses on any mismatch. If the host uses its own splitter, the verdict says "declared, not verified". The judge analyses one stage at a time and never pools data across different traffic shares.

**Partial records.** The `p_old` of the options not chosen is unknown, so doubly robust uses this per-record term instead:
  `sum over options of p_new * q(x, option) + w * (r - q(x, a)) - r`
It averages to zero when the two policies are identical, but is not exactly zero on each record. IPW and self-normalized IPW still give exactly zero. The unsupported-mass check cannot run, so the verdict says so and relies on the mean-weight check.

## 5. When to refuse

Return `INCONCLUSIVE` with a reason code when any of these fails. Limits are configurable defaults and judgment calls, not theory.

| Check | Default limit | Why |
| --- | --- | --- |
| Unsupported mass: new-policy probability on options the old policy never takes (cannot run on partial records) | over 1% | Nothing was observed there |
| Mean weight should be 1 | more than 3 standard errors away | Catches bad propensities and missing support |
| Effective sample size | under 100 | A few records carry the answer |
| Decisions past the outcome window with no outcome | over 5% | Missing outcomes are rarely random. A metric may declare "no event means 0" |
| Difference in that missing rate between versions | over 2 percentage points | Versions that lose different outcomes are not comparable |
| Units (clusters) | under 30 | Standard errors are unreliable |

Decisions still inside the outcome window are excluded from the analysis. They do not count as missing, and they are excluded even if an outcome has already arrived. For logged evidence, also report the missing rate by action.

Randomized evidence is also checked within each stage:

| Refuse when | Why |
| --- | --- |
| A decision has no assignment record (reason code `NOT_RANDOMIZED`) | Two version labels may just be before and after a rollout |
| The two versions do not overlap in time | The task mix may have moved between them |
| A unit appears in both versions | The arms are not separate |
| The count of units per version misses the planned share (chi-square p < 0.001) | The split did not happen as declared |

Effective sample size alone is not enough. In a prototype where the new policy put 27% of its probability on an option the old one never took, effective sample size still looked healthy at 61% of records, while IPW's 95% interval never contained the truth. Mean weight, at 0.73, gave it away.

## 6. Verdicts

An **AnalysisPlan** is registered and hashed before outcomes are read: baseline version, candidate version, the candidate's training cutoff (for logged evidence), primary metric and direction, smallest difference that matters (`margin`), guardrail metrics with their own directions and margins, the outcome source (and grader version) that counts for each metric, alpha, outcome window and number of looks. Changing a plan creates a new plan.

With interval [L, U] for the improvement in the primary metric, apply in order:
1. `EQUIVALENT` if L > -margin and U < margin
2. `BETTER` if L > 0
3. `WORSE` if U < 0
4. `INCONCLUSIVE` otherwise, with the approximate sample size needed

**Guardrails veto.** With interval [L, U] for the improvement in a guardrail metric, apply in order:
1. `SAFE` if L > -margin
2. `HARMED` if U < 0
3. `UNCLEAR` otherwise

A change advances only if the primary metric is `BETTER` and every guardrail is `SAFE`. `EQUIVALENT` never advances. Guardrails are never averaged into the primary metric. If a change is meant to save money, cost is the primary metric and quality is a guardrail.

**Looking twice costs something.** Each planned look uses alpha divided by the number of looks. Conservative, simple and valid.

**A test set wears out.** An agent that tries many changes on one evaluation set will eventually pass by luck: 20 useless candidates tested at 2.5% each give about a 40% chance of at least one false win if the tests are independent. An `EvalBudget` fixes the number of candidates per evaluation set, divides alpha across them, records every attempt including failures, and then requires fresh data.

**Graders drift.** On a random anchor sample, collect both grader and human scores. A constant grader bias cancels out in a comparison. A bias that differs between versions does not. So test (grader minus human) for the new version against the same gap for the old one, and refuse the verdict if that shift could exceed the margin.

## 7. Gate

`proposed -> offline -> canary -> ramp -> promoted`, with exits to `rejected`, `rolled_back` and `needs_evidence`.

- Each transition stores the verdict, plan hash and data cutoff (a sequence number) that justified it.
- A transition forward needs a `BETTER` primary metric and every guardrail `SAFE`.
- No state can be skipped. `INCONCLUSIVE` never advances.
- In canary and ramp, `WORSE` or a `HARMED` guardrail triggers rollback.
- An `UNCLEAR` guardrail holds the candidate for more evidence.

## 8. Milestones

One milestone, one pull request, one note. Do not start the next until the owner merges.

Statistical tests carry the `stats` marker, use fixed seeds and run in CI on every pull request. Each uses 2,000 replications of 2,000 records unless stated. The coverage band is 95% plus or minus three simulation standard errors.

Coverage is measured with refusals switched off, over all replications: the tests call the estimators directly, and only the judge refuses. The refusal rate is tested separately: at most 2% in healthy setups and at least 99% in the unsupported-option setup.

**M0. Skeleton**
- Check that `gainproof` is free on PyPI, including close spellings. If it is not, stop and offer three free names.
- uv project, src layout, ruff, mypy strict, pytest, import-linter, `poe check`, GitHub Actions.
- *Proof:* CI is green, and a scratch branch with a forbidden import fails it. Link both runs.

**M1. Records and store**
- Section 3 in full.
- *Proof:* every rejection rule has a test, raw SQL UPDATE and DELETE both fail, a late correction or a backdated outcome changes today's read but not an earlier `as_of` read, callers cannot set `recorded_at` or the sequence number, and two toy domains share one store.

**M2. Known-truth simulator, IPW and self-normalized IPW**
- Simulator over a finite set of contexts, so any policy's true value is an exact sum. It must support poor overlap, unsupported options, repeated units and zero true effect.
- Section 5 checks.
- *Proof:* 95% intervals cover the truth in 93.5% to 96.5% of replications for both estimators, identical policies give exactly zero, and the unsupported-option case is refused with the right reason code.

**M3. Doubly robust, paired and randomized**
- *Proof:*
  - Doubly robust meets the same coverage band with a good reward model and with a deliberately bad one.
  - It has lower variance than IPW with the good model. Do not claim it always beats self-normalized IPW.
  - Identical policies give exactly zero on full records.
  - With users randomized and 10 decisions each, clustered intervals meet the band and the unclustered ones fall below 90%.

**M4. Judge**
- Section 6 in full.
- *Proof:* (a refusal counts as "not `BETTER`" and stays in the denominator)
  - A backdated outcome added today does not change yesterday's verdict.
  - With no true effect, `BETTER` appears in at most 3.5% of replications.
  - With no true effect and five looks, false alarms in either direction stay at or below 5%.
  - A budget of 20 useless candidates gives at least one false win in at most 5% of runs.
  - A grader that favors the new version is refused, and one with a constant bias is not.

**M5. Real data: Open Bandit**
- Adapter in `adapters/open_bandit`, using the small sample in the `obd/` folder of github.com/st-tech/zr-obp. Download it with a pinned checksum and do not commit it. Report the data's license terms before using it.
- Two policies ran side by side there, so the answer can be checked: use the Thompson Sampling logs to estimate the uniform random policy, then compare with the random policy's own logs. The random logs' average is also an estimate, so compare using both intervals, and report the interval for the difference between the two, which is the one that decides agreement.
- That dataset records only the chosen item's propensity, so its records are partial (sections 3 and 4). Do not fill in the rest.
- The data appears to have no user ID. Do not invent one: leave `unit_id` empty, treat each record as its own cluster and state that intervals cannot be clustered by user.
- The sample shows several items at once. Lists stay out of scope: treat each position as its own decision and state in the output that this assumes positions do not affect each other.
- *Proof:* one command prints estimate, interval, on-policy value and diagnostics. Clicks are rare, so a wide interval or a refusal is an acceptable result. Report whatever comes out.

**M6. Gate and end-to-end demo**
- Section 7, plus `examples/support_agent`: a simulated agent choosing among four response strategies. No LLM calls.
- *Proof:* one command runs three candidates. The better one is promoted, the worse one is rejected or rolled back, and the one that only fools the grader is refused with the grader check named. The core diff for adding this second domain is empty.

**M7. Release**
- README with a five-minute quickstart, a "when not to use this" section, and results copied from command output. A guide to writing an adapter in under 100 lines.
- *Proof:* the quickstart runs from a clean environment using only the README. The owner creates the v0.1.0 release on GitHub.

## 9. Later, in likely order

Ranked lists, sequential tests that allow continuous looking, estimated propensities with sensitivity analysis, a Postgres store, real LLM agents.
