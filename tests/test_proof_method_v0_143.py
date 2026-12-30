"""Proof method: f-order, checked options, and a proved small ending."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spider.cards import Card
from spider.checked_options import order_by_checked_options
from spider.deal import load_deal
from spider.engine import Column, SpiderState
from spider.endgame_exact import (
    clear_endgame_cache,
    endgame_is_small,
    proof_remaining,
    prove_small_endgame,
)
from spider.human_strategy.evaluation import admissible_remaining
from spider.metrics import replay_actions
from spider.opening_search import search_from_opening
from spider.packed_heap import pack_lane_key
from spider.research_actions import all_legal_actions


def _ka(suit: str):
    return [Card(suit, rank) for rank in range(13, 0, -1)]


def _state(columns, foundations) -> SpiderState:
    while len(columns) < 10:
        columns.append(Column([], []))
    return SpiderState(columns, [], foundations)


def _parking() -> SpiderState:
    """Clubs need a reveal between joins. Assembly counts three. The play takes four."""

    foundations = [_ka(suit) for suit in ("s", "h", "d", "c", "s", "h", "d")]
    columns = [
        Column([Card("c", 13)], [Card("c", 8)]),
        Column([], [Card("c", rank) for rank in range(7, 0, -1)]),
        Column([], [Card("c", rank) for rank in range(12, 8, -1)]),
    ]
    return _state(columns, foundations)


def test_proof_lane_orders_by_f_then_h_then_g():
    low = pack_lane_key("proof", (5, 4, 1), 0)
    high = pack_lane_key("proof", (6, 0, 5), 9)
    assert low < high


def test_opening_of_the_real_deal_stays_on_the_fast_bound():
    opening = SpiderState.from_cards(load_deal(ROOT / "deals" / "4925153.txt"))
    assert endgame_is_small(opening) is False
    assert proof_remaining(opening) == admissible_remaining(opening) == 61


def test_checked_options_keep_every_legal_move_and_prefer_the_join():
    state = _parking()
    legal = all_legal_actions(state)
    ordered = order_by_checked_options(state, legal)
    assert set(ordered) == set(legal)
    assert len(ordered) == len(legal)
    assert ordered[0] in legal
    # A free park and the joining move can share an f. The join stays available.
    assert (1, 0, 7) in ordered


def test_small_endgame_proof_matches_the_replayed_minimum():
    clear_endgame_cache()
    state = _parking()
    assert endgame_is_small(state) is True
    assert admissible_remaining(state) == 3
    proof = prove_small_endgame(state)
    assert proof.proved is True
    assert proof.optimal is True
    assert proof.remaining == 3
    end = state.clone()
    assert replay_actions(end, list(proof.actions)) == 3
    assert end.is_solved()
    assert proof_remaining(state) == 3
    cached = prove_small_endgame(state)
    assert cached.stop_reason == "cached"
    assert cached.remaining == 3


def test_opening_search_uses_the_proof_lane_and_not_the_planner():
    import spider.opening_search as opening_search

    tree = ast.parse(Path(opening_search.__file__).read_text(encoding="utf-8"))
    modules = [
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    ]
    assert not any(
        "plan_search" in name or "reveal_aware" in name or "purposeful_macro" in name
        for name in modules
    )
    foundations = [_ka(suit) for suit in ("s", "h", "d", "c", "s", "h", "d")]
    left = _ka("c")
    columns = [Column([], left[:10]), Column([], left[10:])]
    opening = _state(columns, foundations)
    result = search_from_opening(
        opening,
        time_limit_s=3.0,
        max_unique=40,
        rss_abort_mb=1024,
        cost_ceiling=20,
    )
    assert result["lanes"] == ["proof"]
    assert result["ceiling_kind"] == "admissible_cap"
    assert result["solved"] is True
    assert result["proof"] is True
    assert result["solution_g"] == 1


def test_a_ceiling_below_the_opening_bound_is_a_proof():
    opening = SpiderState.from_cards(load_deal(ROOT / "deals" / "4925153.txt"))
    result = search_from_opening(
        opening,
        time_limit_s=5.0,
        max_unique=50,
        rss_abort_mb=1024,
        cost_ceiling=40,
    )
    assert result["ceiling_kind"] == "admissible_cap"
    assert result["cost_ceiling"] == 40
    assert result["lower_bound_prunes"] > 0
    assert result["solved"] is False
    assert result["proof"] is True
    incumbent = search_from_opening(
        opening,
        time_limit_s=5.0,
        max_unique=2,
        rss_abort_mb=1024,
        incumbent_cost=172,
    )
    assert incumbent["ceiling_kind"] == "admissible_incumbent"
    assert incumbent["cost_ceiling"] == 171
    assert incumbent["proof"] is False
