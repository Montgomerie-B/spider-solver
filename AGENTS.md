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

- Current release: v0.146 deal-suit credit on `local/deal-suit-credit-v0-146` at `0eef2adb0ec769ef6667c7425a6b46b91d258170`. The external leaderboard count 119 is not a replayed line and is not an incumbent. This does not prove that 135 is minimum, and it does not find a 119 game. The 172, 185, and 135 solution files are unchanged. `SOLVER_VERSION` in `src/spider/hardware.py` stays `0.102`. `dist/` was not rebuilt.
- A dealt card is a suit action only when it lands on the next higher rank of the same suit. A king is placed on top, so it cannot join or complete a run. A target in the same deal row, or in a later row, is not a landing pad yet. Deal 4925153's opening credit is 40 of 50 stock cards, so the admissible remainder is 61. Crediting all 50 cards still leaves the raw residue 46. The deal-and-reveal component is still 5. Move 1 stays inside ceiling 134 and inside score 119. A ceiling below 61 proves there is no win.
- No corrected-cost game at or below 119 contains the first 58 actions of `solutions/4925153_assisted_135.moves`. That prefix is the position after the route's last deal: `g = 58`, `h = 59`, stock empty. The exact search under remaining ceiling 61 finishes with no win. The same miss holds for actions 64, 65, and 66. Action 57 stays open. Its last row can still join all 10 cards, so the new credit does not raise that position: `g = 57`, `h = 51`. From action 112 the replayed tail costs 23 and is a minimum. On this route `g + h` still first exceeds 119 at action 66 and first exceeds 134 at action 112.
- The Play Lab file replays at corrected cost 135, path hash `40c834b405e86c2f`, eight foundations, five deals, and 135 paid actions. The admissible remainder stays within the true remaining cost on every prefix, and it is consistent on every edge of this route. From action 112 a proof search with ceiling 22 expands nothing and proves no cheaper tail. On the 172 route, `g + h` still first exceeds 171 at `g = 167`.
- An opening proof search for deal 4925153 uses that replayed cost as the incumbent, so the ceiling is 134. The search does not play the 135 route. A finished search with no win would prove that no cheaper game exists. A time, unique, or memory stop does not. The Play Lab button for deal 4925153 still widens prefixes of the authenticated 140 seed and adopts replayed campaign files on its own. Strategy-guided cold search still passes no remainder.
- Opening search uses one proof lane ordered by `g + h`, with this admissible remainder. Checked options reorder legal moves and keep every one. A small stock-empty root is proved exactly once; that proved cost can raise `h`, and a time or unique stop inside that proof is ignored. Column symmetry while stock remains was not added. A column permutation is an automorphism only together with the same permutation of every remaining deal row, and reachable states do not reorder the stock. At the opening all ten future-stock signatures differ. At action 57 one pair matches, the two clubs threes.
- Deal 4925153 still widens prefixes of the authenticated route from prefix length 1. A finished prefix is not a claim that move 1 was searched. Any other loaded deal starts the proof-lane opening search: compact nodes, ceiling 300, the admissible remainder, no planner, and no packaged 140 seed. A time, unique, or memory stop is not a proof.
- v0.139 reveal-aware heart macros stay on `local/reveal-aware-heart-macros-v0-139` and stay inconclusive. Gate B passed from checkpoint 158 without reference actions: `Kh` through `7h` at `g = 159`, `h = 12`, `f = 171`, face-down 1 to 0. Gate C recorded one compound endpoint above the `f <= 170` screen and was not continued. Do not merge that branch, v0.143, v0.144, v0.145, or v0.146 into `main` without approval. Do not open another suit or length milestone.
- Known baseline: `tests/test_human_strategy_v0_120.py::test_a_short_live_solve_shares_probes_and_keeps_the_deep_cap_idle` can return `PLANNING_STALL` instead of `TIME_LIMIT`. `tests/test_search_kernel_consolidation_v0_57.py::test_kernel_stop_reasons_unique_and_time_and_cost` and `tests/test_global_search_v0_126.py::test_continuation_ordering_is_deterministic_and_reports_the_limit` expect `time_limit_s=0.0` to stop at once. The kernel, including at `a4f6f4613139bc6bb71d57f7170063e606139e43`, treats a non-positive limit as no deadline, so those assertions fail. Strategy-guided cold search does not use the remainder, and this sprint did not change that deadline rule. Do not weaken these tests.
