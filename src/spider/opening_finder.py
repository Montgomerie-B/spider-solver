"""From-move-1 search that stops at the first complete game.

A caller can resume the stored frontier after a memory stop. The open
heaps stay on disk with that frontier, so a resume does not load them
all back into RAM. This is not the proof search in ``opening_search``.
It does not load a replayed incumbent into the search, and a win is not
a minimum. A later proof search keeps a cheaper replayed game as its ceiling.
"""

from __future__ import annotations

from typing import Optional

from spider.engine import SpiderState
from spider.global_search_experiment import search_strategy_guided
from spider.opening_search import OPENING_CEILING


def ceiling_after_found_game(
    found_cost: int,
    replayed_cost: Optional[int] = None,
) -> int:
    """Ceiling a later proof search can use after a replayed find.

    The found game excludes only strictly dearer lines. A replayed game
    that costs the same or less stays the tighter cap. Neither number is
    a proof that the found game is minimum.
    """

    ceiling = int(found_cost) - 1
    if replayed_cost is not None:
        ceiling = min(ceiling, int(replayed_cost) - 1)
    return ceiling


def find_from_opening(
    opening: SpiderState,
    *,
    time_limit_s: float,
    max_unique: int,
    rss_abort_mb: float,
    cost_ceiling: int = OPENING_CEILING,
    replayed_cost: Optional[int] = None,
    seed: int = 0,
    spill_dir: Optional[str] = None,
    spill_rss_fraction: float = 0.50,
    progress=None,
) -> dict:
    """Search from the dealt position and stop at the first solved state.

    The search is the cold strategy-guided finder: legal moves stay, the
    admissible remainder is not a prune, and no incumbent is loaded.
    ``replayed_cost`` is consulted only after a replayed win, and only to
    keep a cheaper published game as the advisory proof ceiling.
    ``spill_dir`` keeps the frontier so a later call continues this search.
    ``progress(result)`` is telemetry and does not change the search.
    """

    found = search_strategy_guided(
        opening,
        time_limit_s=float(time_limit_s),
        max_unique=int(max_unique),
        rss_abort_mb=float(rss_abort_mb),
        seed=int(seed),
        mode="cold",
        incumbent_cost=None,
        cost_ceiling=int(cost_ceiling),
        spill_dir=spill_dir,
        spill_rss_fraction=float(spill_rss_fraction),
        progress_hook=progress,
    )
    solved = bool(found.solved and found.replay_ok and found.solution_g is not None)
    solution_g = int(found.solution_g) if solved else None
    found_ceiling = None if solution_g is None else int(solution_g) - 1
    if solved:
        proof_ceiling = ceiling_after_found_game(solution_g, replayed_cost)
        if replayed_cost is not None and int(replayed_cost) - 1 <= found_ceiling:
            kind = "replayed_incumbent"
        else:
            kind = "found_game"
    elif replayed_cost is not None:
        proof_ceiling = int(replayed_cost) - 1
        kind = "replayed_incumbent"
    else:
        proof_ceiling = None
        kind = "none"
    return {
        "stop_reason": found.stop_reason,
        "unique": found.unique,
        "expanded": found.expanded,
        "solved": solved,
        "solution_g": solution_g,
        "solution_actions": list(found.actions) if solved else [],
        "replay_ok": solved,
        "proof": False,
        "found_ceiling": found_ceiling,
        "proof_ceiling": proof_ceiling,
        "ceiling_kind": kind,
        "replayed_cost": None if replayed_cost is None else int(replayed_cost),
        "search_ceiling": found.cost_ceiling,
        "search_ceiling_kind": found.ceiling_kind,
    }
