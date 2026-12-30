"""The replayed 135 cannot reach a corrected cost of 119 after its last deal.

119 is an external score. It is not installed as an incumbent. The proof is
one prefix of the verified route, not a claim about every other line.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spider.benchmark_corridor import earliest_proved_miss, prove_prefix_against_score
from spider.deal import load_deal
from spider.engine import SpiderState
from spider.human_strategy.evaluation import admissible_remaining, stock_rows
from spider.metrics import parse_moves_file
from spider.opening_search import replayed_incumbent_cost

DEAL = ROOT / "deals" / "4925153.txt"
MOVES = ROOT / "solutions" / "4925153_assisted_135.moves"
SCORE = 119


def _opening() -> SpiderState:
    return SpiderState.from_cards(load_deal(DEAL))


def _actions():
    return parse_moves_file(MOVES)


def test_score_corridor_does_not_import_the_planner_or_lower_the_incumbent():
    source = (ROOT / "src" / "spider" / "benchmark_corridor.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    modules = [
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    ]
    assert not any(
        "plan_search" in name or "reveal_aware" in name or "purposeful_macro" in name
        for name in modules
    )
    assert "incumbent_cost" not in source
    assert replayed_incumbent_cost("4925153") == 135


def test_actions_66_through_64_of_the_135_miss_119():
    report = earliest_proved_miss(
        _opening(),
        _actions(),
        SCORE,
        high=66,
        low=64,
        time_limit_s=10.0,
        max_unique=2000,
        rss_abort_mb=1024,
    )
    assert report["earliest_index"] == 64
    assert report["open_index"] is None
    assert [item["index"] for item in report["reports"]] == [66, 65, 64]
    assert all(item["misses"] and item["proof"] and not item["solved"] for item in report["reports"])
    assert all(item["ceiling_kind"] == "admissible_cap" for item in report["reports"])
    assert report["reports"][1]["cost_ceiling"] == SCORE - 65
    assert "first 65 actions" in report["reports"][1]["text"]


def test_the_135_after_its_last_deal_cannot_reach_119():
    actions = _actions()
    opening = _opening()
    from spider.benchmark_corridor import replay_prefix

    state, spent = replay_prefix(opening, actions, 58)
    assert spent == 58
    assert stock_rows(state) == 0
    assert not state.stock
    assert admissible_remaining(state) == 59
    report = prove_prefix_against_score(
        opening,
        actions,
        58,
        SCORE,
        time_limit_s=30.0,
        max_unique=8000,
        rss_abort_mb=1024,
    )
    assert report["room"] == 61
    assert report["cost_ceiling"] == 61
    assert report["ceiling_kind"] == "admissible_cap"
    assert report["stop_reason"] == "complete"
    assert report["proof"] is True
    assert report["solved"] is False
    assert report["misses"] is True
    assert report["unique"] < 8000
    assert "first 58 actions" in report["text"]


def test_the_tight_tail_of_the_135_is_found_under_its_own_cost():
    report = prove_prefix_against_score(
        _opening(),
        _actions(),
        112,
        135,
        time_limit_s=10.0,
        max_unique=500,
        rss_abort_mb=1024,
    )
    assert report["solved"] is True
    assert report["proof"] is True
    assert report["misses"] is False
    assert report["solution_g"] == 23
    assert report["total_g"] == 135
    assert report["ceiling_kind"] == "admissible_cap"


def test_a_capped_search_does_not_count_as_a_miss():
    report = prove_prefix_against_score(
        _opening(),
        _actions(),
        57,
        SCORE,
        time_limit_s=5.0,
        max_unique=2,
        rss_abort_mb=1024,
    )
    assert report["proof"] is False
    assert report["misses"] is False
    assert report["solved"] is False
    assert "does not prove" in report["text"]
