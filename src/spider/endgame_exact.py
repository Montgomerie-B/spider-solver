"""Exact remaining cost for a small stock-empty ending.

The result is used only after the search completes. A finished search with a
replayed win is the minimum. A finished search with no win says every solution
costs more than the ceiling. A time, unique, or memory stop is not stored.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from spider.engine import SpiderState
from spider.human_strategy.evaluation import admissible_remaining
from spider.metrics import replay_actions
from spider.packed_state import pack_state, pack_whole_game_identity, unpack_state
from spider.research_actions import all_legal_actions, face_down_count, stock_rows
from spider.search_kernel import SearchLimits, reconstruct_path, run_search

# Thirteen-card endings fit. A late tableau with most suits already home also fits.
MAX_TABLEAU_CARDS = 26
MAX_LATE_CARDS = 40
LATE_FOUNDATIONS = 6
LATE_FACE_DOWN = 4
EXACT_CEILING = 48
EXACT_UNIQUE = 20_000
EXACT_TIME_S = 2.0

_CACHE: dict[bytes, Tuple[int, bool]] = {}


@dataclass(frozen=True)
class EndgameProof:
    """One attempt to prove the remaining corrected cost."""

    proved: bool
    remaining: Optional[int]
    optimal: bool
    actions: tuple
    stop_reason: str


def clear_endgame_cache() -> None:
    _CACHE.clear()


def tableau_card_count(state: SpiderState) -> int:
    return sum(len(column.face_down) + len(column.face_up) for column in state.columns)


def endgame_is_small(state: SpiderState) -> bool:
    """True when a nested exact search is small enough to run from the bound."""

    if stock_rows(state) != 0 or state.stock:
        return False
    cards = tableau_card_count(state)
    if cards <= MAX_TABLEAU_CARDS:
        return True
    return (
        len(state.foundations) >= LATE_FOUNDATIONS
        and face_down_count(state) <= LATE_FACE_DOWN
        and cards <= MAX_LATE_CARDS
    )


def prove_small_endgame(state: SpiderState) -> EndgameProof:
    """Prove the minimum remaining cost, or a ceiling lower bound, for a small ending."""

    if state.is_solved():
        return EndgameProof(True, 0, True, (), "complete")
    if not endgame_is_small(state):
        return EndgameProof(False, None, False, (), "not small")
    key = pack_whole_game_identity(state)
    cached = _CACHE.get(key)
    if cached is not None:
        remaining, optimal = cached
        return EndgameProof(True, remaining, optimal, (), "cached")
    base = int(admissible_remaining(state))
    ceiling = max(EXACT_CEILING, base)
    store = pack_state(state)
    kr = run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(
            max_unique=EXACT_UNIQUE,
            time_limit_s=EXACT_TIME_S,
            rss_abort_mb=1024,
            cost_ceiling=ceiling,
            harvest_slack=0,
        ),
        identity_fn=pack_whole_game_identity,
        store_fn=pack_state,
        unpack_fn=unpack_state,
        lane_names=("cost",),
        lane_keys_fn=lambda _state, g: {"cost": (int(g),)},
        is_terminal=lambda item: item.is_solved(),
        actions_fn=all_legal_actions,
        lower_bound_fn=lambda item, _g: admissible_remaining(item),
        representation="compact",
    )
    if kr.stop_reason not in {"complete", "harvested"}:
        return EndgameProof(False, None, False, (), kr.stop_reason)
    if not kr.terminals:
        remaining = ceiling + 1
        _CACHE[key] = (remaining, False)
        return EndgameProof(True, remaining, False, (), kr.stop_reason)
    best = min(kr.terminals, key=lambda item: (int(item["g"]), str(item["store"])))
    actions = tuple(reconstruct_path(kr.nodes, int(best["node"])))
    end = state.clone()
    try:
        replay_g = replay_actions(end, list(actions))
    except Exception:
        return EndgameProof(False, None, False, (), "replay failed")
    if replay_g != int(best["g"]) or not end.is_solved():
        return EndgameProof(False, None, False, (), "replay failed")
    _CACHE[key] = (int(replay_g), True)
    return EndgameProof(True, int(replay_g), True, actions, kr.stop_reason)


def exact_lower_bound(state: SpiderState) -> Optional[int]:
    """Admissible remainder from a completed small-endgame search. None if unproved."""

    if not endgame_is_small(state):
        return None
    proof = prove_small_endgame(state)
    if not proof.proved or proof.remaining is None:
        return None
    return int(proof.remaining)


def proof_remaining(state: SpiderState) -> int:
    """Fast admissible remainder, raised when a small ending is already proved.

    This does not start a search. Call ``prove_small_endgame`` to fill the
    cache. A solved position is 0.
    """

    base = int(admissible_remaining(state))
    if state.is_solved():
        return 0
    if not endgame_is_small(state):
        return base
    cached = _CACHE.get(pack_whole_game_identity(state))
    if cached is None:
        return base
    return max(base, int(cached[0]))
