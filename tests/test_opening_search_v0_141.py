"""Opening-search correctness for the v0.141 review fixes."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _columns(*runs, foundations=None, stock=None):
    from spider.engine import Column, SpiderState

    cols = [Column([], list(run)) for run in runs]
    while len(cols) < 10:
        cols.append(Column([], []))
    return SpiderState(cols, list(stock or []), list(foundations or []))


def _ka(suit: str):
    from spider.cards import Card

    return [Card(suit, rank) for rank in range(13, 0, -1)]


def _near_win():
    foundations = [_ka(suit) for suit in ("s", "h", "d", "c", "s", "h", "d")]
    left = _ka("c")
    return _columns(left[:10], left[10:], foundations=foundations, stock=[])


def test_duplicate_card_ids_do_not_share_a_transposition_slot():
    from spider.cards import Card
    from spider.hash import TranspositionTable, zobrist
    from spider.packed_state import pack_state

    empty = _columns()
    pair = _columns([Card("s", 5), Card("s", 5)])
    assert zobrist(empty) == zobrist(pair)
    assert pack_state(empty) != pack_state(pair)
    table = TranspositionTable()
    table.store(empty, 1)
    assert table.seen_worse_or_equal(pair, 1) is False
    table.store(pair, 4)
    assert table.seen_worse_or_equal(empty, 2) is True
    assert table.seen_worse_or_equal(pair, 3) is False


def test_enumerate_moves_stops_after_a_broken_run():
    from spider.cards import Card

    state = _columns([Card("s", 5), Card("h", 4), Card("s", 3)], [])
    moves = state.enumerate_moves()
    assert moves
    assert {move[2] for move in moves} == {1}


def test_cold_strategy_search_enforces_the_recorded_ceiling():
    from spider.global_search_experiment import search_strategy_guided
    from spider.research_actions import opening_from_deal

    opening = opening_from_deal(ROOT / "deals" / "4925153.txt")
    result = search_strategy_guided(
        opening,
        time_limit_s=2.0,
        max_unique=30,
        rss_abort_mb=1024,
        cost_ceiling=0,
    )
    assert result.cost_ceiling == 0
    assert result.ceiling_kind == "hard_path_cap"
    assert result.max_g == 0


def test_unique_limit_keeps_the_parent_expandable(tmp_path):
    from spider.research_actions import all_legal_actions, opening_from_deal
    from spider.packed_state import pack_state, pack_whole_game_identity, unpack_state
    from spider.search_kernel import SearchLimits, run_search

    opening = opening_from_deal(ROOT / "deals" / "4925153.txt")
    store = pack_state(opening)
    limits = dict(
        time_limit_s=5.0,
        rss_abort_mb=1024,
        cost_ceiling=50,
        spill_dir=str(tmp_path / "frontier.sqlite"),
        spill_rss_fraction=0,
    )
    common = dict(
        identity_fn=pack_whole_game_identity,
        store_fn=pack_state,
        unpack_fn=unpack_state,
        lane_names=("cost",),
        lane_keys_fn=lambda state, g: {"cost": (int(g),)},
        actions_fn=all_legal_actions,
        is_terminal=lambda state: state.is_solved(),
        representation="compact",
    )
    first = run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(max_unique=2, **limits),
        **common,
    )
    assert first.stop_reason == "unique limit"
    assert first.unique == 2
    assert first.closed_g is not None and first.closed_g < 50
    second = run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(max_unique=8, **limits),
        **common,
    )
    assert second.unique > 2


def test_reference_heap_resume_accepts_tuples(tmp_path):
    from spider.research_actions import all_legal_actions, opening_from_deal
    from spider.packed_state import pack_state, pack_whole_game_identity, unpack_state
    from spider.search_kernel import SearchLimits, run_search

    opening = opening_from_deal(ROOT / "deals" / "4925153.txt")
    store = pack_state(opening)
    spill = tmp_path / "reference.sqlite"

    def keys(state, g):
        return {"cost": (int(g),), "alt": (int(g),)}

    common = dict(
        identity_fn=pack_whole_game_identity,
        store_fn=pack_state,
        unpack_fn=unpack_state,
        lane_names=("cost", "alt"),
        lane_keys_fn=keys,
        actions_fn=all_legal_actions,
        is_terminal=lambda state: False,
        representation="reference",
    )
    first = run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(
            max_unique=4,
            time_limit_s=5.0,
            rss_abort_mb=1024,
            spill_dir=str(spill),
            spill_rss_fraction=0,
        ),
        **common,
    )
    assert first.stop_reason == "unique limit"
    second = run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(
            max_unique=12,
            time_limit_s=5.0,
            rss_abort_mb=1024,
            spill_dir=str(spill),
            spill_rss_fraction=0,
        ),
        **common,
    )
    assert second.unique > first.unique


def test_resumed_search_keeps_a_terminal(tmp_path):
    from spider.packed_state import pack_state, pack_whole_game_identity, unpack_state
    from spider.research_actions import all_legal_actions
    from spider.search_kernel import SearchLimits, run_search

    opening = _near_win()
    store = pack_state(opening)
    spill = tmp_path / "solved.sqlite"
    common = dict(
        identity_fn=pack_whole_game_identity,
        store_fn=pack_state,
        unpack_fn=unpack_state,
        lane_names=("cost",),
        lane_keys_fn=lambda state, g: {"cost": (int(g),)},
        actions_fn=all_legal_actions,
        is_terminal=lambda state: state.is_solved(),
        representation="compact",
    )
    first = run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(
            max_unique=40,
            time_limit_s=3.0,
            rss_abort_mb=1024,
            cost_ceiling=20,
            harvest_slack=0,
            spill_dir=str(spill),
            spill_rss_fraction=0,
        ),
        **common,
    )
    assert first.terminals
    resumed = run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(
            max_unique=40,
            time_limit_s=3.0,
            rss_abort_mb=1024,
            cost_ceiling=20,
            harvest_slack=0,
            spill_dir=str(spill),
            spill_rss_fraction=0,
        ),
        **common,
    )
    assert resumed.terminals
    assert int(resumed.terminals[0]["g"]) == int(first.terminals[0]["g"])


def test_beam_discard_is_not_reported_as_a_minimum():
    from spider.research_actions import opening_from_deal
    from spider.search import bounded_finisher

    opening = opening_from_deal(ROOT / "deals" / "4925153.txt")
    result = bounded_finisher(
        opening,
        upper_bound=30,
        time_limit=2.0,
        beam_width=1,
        max_nodes=20,
    )
    assert result.stop_reason == "beam discarded"
    assert result.solved is False


def test_opening_bound_stays_the_deal_figure():
    import inspect

    from spider.human_strategy.evaluation import admissible_remaining
    from spider.research_actions import opening_from_deal

    opening = opening_from_deal(ROOT / "deals" / "4925153.txt")
    # Deal-and-reveal component stays 5. The known-stock residue, with
    # deal credit limited to cards that can join, raises the remainder.
    # Raw assembly stays behind this guard.
    assert admissible_remaining(opening) == 61
    source = inspect.getsource(admissible_remaining)
    assert "stock_rows(state) == 0" in source


def test_opening_search_solves_from_move_zero_without_the_planner():
    import spider.opening_search as opening_search
    from spider.opening_search import has_verified_incumbent, search_from_opening

    tree = ast.parse(Path(opening_search.__file__).read_text(encoding="utf-8"))
    modules = [
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    ]
    assert not any(
        "plan_search" in module or "reveal_aware" in module or "purposeful_macro" in module
        for module in modules
    )
    assert has_verified_incumbent("4925153") is True
    assert has_verified_incumbent("other-deal") is False
    result = search_from_opening(
        _near_win(),
        time_limit_s=3.0,
        max_unique=40,
        rss_abort_mb=1024,
        cost_ceiling=20,
    )
    assert result["lanes"] == ["proof"]
    assert result["solved"] is True
    assert result["replay_ok"] is True
    assert result["proof"] is True


def test_widened_route_text_does_not_claim_the_opening_was_searched():
    from spider.unattended_optimiser import EXHAUSTED_ROUTE_TEXT

    assert "exhausted" in EXHAUSTED_ROUTE_TEXT
    assert "No cheaper game remains" not in EXHAUSTED_ROUTE_TEXT
    assert "Move 1" in EXHAUSTED_ROUTE_TEXT


def test_recover_uses_the_resume_frontier_path(tmp_path):
    from spider.packed_state import pack_state, pack_whole_game_identity, unpack_state
    from spider.research_actions import all_legal_actions, opening_from_deal
    from spider.search_kernel import SearchLimits, run_search
    from spider.unattended_optimiser import (
        RETAINED_FRONTIER_TEXT,
        OptimiserCampaign,
    )

    opening = opening_from_deal(ROOT / "deals" / "4925153.txt")
    store = pack_state(opening)
    spill = tmp_path / "kept.sqlite"
    run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(
            max_unique=3,
            time_limit_s=5.0,
            rss_abort_mb=1024,
            spill_dir=str(spill),
            spill_rss_fraction=0,
        ),
        identity_fn=pack_whole_game_identity,
        store_fn=pack_state,
        unpack_fn=unpack_state,
        lane_names=("cost",),
        lane_keys_fn=lambda state, g: {"cost": (int(g),)},
        actions_fn=all_legal_actions,
        is_terminal=lambda state: False,
        representation="compact",
    )
    campaign = OptimiserCampaign(tmp_path / "campaign")
    campaign.campaign["jobs"] = [
        {
            "id": "j3",
            "state": "running",
            "identity": {
                "configuration": {
                    "frontier_generation": 2,
                    "resume_frontier": str(spill),
                }
            },
        }
    ]
    campaign.recover_running(requested_stop=True)
    job = campaign.campaign["jobs"][0]
    assert job["frontier_retained"] is True
    assert job["frontier_path"] == str(spill)
    assert job["identity"]["configuration"]["frontier_generation"] == 2
    assert RETAINED_FRONTIER_TEXT in campaign.campaign["activity"][-1]
    assert "was not retained" not in campaign.campaign["activity"][-1]

    missing = OptimiserCampaign(tmp_path / "missing")
    missing.campaign["jobs"] = [
        {
            "id": "j4",
            "state": "running",
            "identity": {
                "configuration": {
                    "frontier_generation": 2,
                    "resume_frontier": str(tmp_path / "absent.sqlite"),
                }
            },
        }
    ]
    missing.recover_running(requested_stop=False)
    reset = missing.campaign["jobs"][0]
    assert reset["frontier_retained"] is False
    assert reset["identity"]["configuration"]["frontier_generation"] == 0
    assert "resume_frontier" not in reset["identity"]["configuration"]
