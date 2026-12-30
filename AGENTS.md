# Spider Solitaire Solver — Agent-managed Git workflow

This file defines the **default development handoff** for the repository. Read it at the start of every Grok Build / coding-agent assignment. The project owner should not need to open PowerShell to stage files, commit releases, create branches or push work.

## Ownership and intent

- **Coding agent (Grok Build or other agent with the working checkout):** owns local branch synchronisation, selective staging, commits, pushes, and factual reporting.
- **ChatGPT with the connected GitHub account:** can verify remote commits, create branches, inspect diffs, review, create issues and coordinate pull requests.
- **Project owner:** supplies requirements and approves changes when needed; does not act as a routine Git operator.
- A previous release prompt's boilerplate such as "Do not commit or push" is superseded by this workflow **when the project owner instructs the agent to use this new default**. Explicit later instructions from the owner take precedence. Never merge into `main` without separate owner approval.

## Before editing

1. Inspect `git status --short --untracked-files=all`, `git branch --show-current`, `git rev-parse HEAD`, and `git remote -v`. Confirm `origin` is `https://github.com/Montgomerie-B/spider-solver.git`.
2. Fetch remote refs. Use the explicitly designated release branch, creating it only if it does not already exist. If the branch exists remotely, check it out / track it and synchronise with a **fast-forward only** pull. Never silently reset, stash or discard unexpected local work.
3. Verify the actual baseline commit and record known unresolved regressions before making changes. Never assume GitHub `main` matches the active development branch.

## After completing work

1. Run the relevant tests and independent replay checks. Distinguish newly introduced regressions from documented baseline failures. Do not alter rules, tests or verified solutions merely to make a run green.
2. Stage **only intended paths**, explicitly including new modules, fixtures, documentation and tests. Review `git status --short --untracked-files=all`, `git diff --cached --check`, `git diff --cached --name-status`, and `git diff --cached --stat`. Do not stage secrets, private credentials, large temporary products or unrelated generated files.
3. Create a descriptive commit on the assigned feature branch. Push it to `origin` and verify the remote branch SHA matches the new local HEAD. A known pre-existing failure may be documented in a research checkpoint; do not claim the suite passed. If new work is incomplete, mark the commit and report as **WIP** rather than claiming a finished release.
4. Report the branch, full commit SHA, GitHub link, files changed, test outcomes, remaining blockers and clean/dirty working-tree state. The owner must **not** be given routine staging, commit or push commands.

## Safety boundaries

- **No direct pushes to `main`**, auto-merge, force push, history rewrite of published commits, deletion of branches, or changes to the verified 172/185 solution files without explicit approval.
- Never bypass repository security policies or authentication. If credentials/permissions block a push, explain the exact one-time connection problem instead of suggesting routine PowerShell as the normal workflow.
- Preserve independent cold-search provenance, exact engine legality, corrected MobilityWare move accounting (including zero-cost whole-column transfers), and full eight-foundation replay validation for any claimed solution.
- Known baseline issue at v0.126/v0.127: `tests/test_human_strategy_v0_120.py::test_a_short_live_solve_shares_probes_and_keeps_the_deep_cap_idle` can return `PLANNING_STALL` instead of `TIME_LIMIT` in full-suite runs. Report this openly; do not silently weaken the test.
- A branch push is not a production deployment or a merge. ChatGPT can review the remote code and prepare a pull request when appropriate.

## Current release handoff

- Current release: v0.142 known-stock admissible bound on `local/known-stock-bound-v0-142` at `498a6a39f39b6cb1b427268e386a13537d4d5d74`. This is a bound sprint, not a heart-macro milestone. It does not establish a 171 game. The 172 and 185 solution files are unchanged. `SOLVER_VERSION` in `src/spider/hardware.py` stays `0.102`. `dist/` was not rebuilt.
- The admissible bound was tightened for a full deal while stock remains. The deal-and-reveal component is unchanged: 44 face-down cards and 5 deals still give 5. Cards still to be dealt count as singleton intervals, and each dealt card is credited with one suit action. Deal 4925153's opening remainder is 51, which is 5 deals plus a 46-join residue. A partial fixture stays on the deal-and-reveal figure. With an empty stock the bound matches the previous maximum of the reveal figure and stock-empty assembly. Replay of the 172, 185, 158, and 157 routes keeps the bound within the true remaining cost. On the 172 route, `g + h` still first exceeds 171 at `g = 167`, because that route spends the residue. A state that still has the opening residue of 51 cannot beat a verified 172 once `g` reaches 121. Cold search still passes no admissible remainder and keeps ceiling 300.
- Deal 4925153 still widens prefixes of the authenticated route from prefix length 1. A finished prefix is not a claim that move 1 was searched. Any other loaded deal starts a separate opening search: one cost lane, compact nodes, ceiling 300, no planner, and no packaged 140 seed. A time, unique, or memory stop is not a proof.
- v0.139 reveal-aware heart macros stay on `local/reveal-aware-heart-macros-v0-139` and stay inconclusive. Gate B passed from checkpoint 158 without reference actions: `Kh` through `7h` at `g = 159`, `h = 12`, `f = 171`, face-down 1 to 0. Gate C recorded one compound endpoint above the `f <= 170` screen and was not continued. Do not merge that branch or v0.142 into `main` without approval. Do not open another suit or length milestone.
- Known baseline: `tests/test_human_strategy_v0_120.py::test_a_short_live_solve_shares_probes_and_keeps_the_deep_cap_idle` can return `PLANNING_STALL` instead of `TIME_LIMIT`. `tests/test_search_kernel_consolidation_v0_57.py::test_kernel_stop_reasons_unique_and_time_and_cost` and `tests/test_global_search_v0_126.py::test_continuation_ordering_is_deterministic_and_reports_the_limit` expect `time_limit_s=0.0` to stop at once. The kernel, including at `a4f6f4613139bc6bb71d57f7170063e606139e43`, treats a non-positive limit as no deadline, so those assertions fail. Cold search does not use the new remainder, and this sprint did not change that deadline rule. Do not weaken these tests.
