"""Replayed 135 for deal 4925153, and the proof ceiling it sets.

The suffix from action 112 is a minimum for that position: the bound says
at least 23, and the replayed tail costs 23. The whole game is not proved
minimum. A 119 game cannot follow this route through action 66.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spider.deal import load_deal
from spider.engine import SpiderState
from spider.human_strategy.evaluation import admissible_remaining, stock_rows
from spider.human_strategy.incumbent import proof_prune
from spider.method_capture import action_path_hash
from spider.metrics import parse_moves_file, replay_actions
from spider.opening_search import (
    has_verified_incumbent,
    replayed_incumbent_cost,
    search_from_opening,
)

DEAL = ROOT / "deals" / "4925153.txt"
MOVES = ROOT / "solutions" / "4925153_assisted_135.moves"
FILE_SHA256 = {
    "2b6087316246b2fc4eb7c31c40cefbd215acf340002737f5aa8a592db0855541",
    "e0ae406d64587fc4c5017b7b6b5bd77aba9910f4d6f4759e3087f5618fa1702f",
}
PATH_HASH = "40c834b405e86c2f"


def _opening() -> SpiderState:
    return SpiderState.from_cards(load_deal(DEAL))


def _walk():
    actions = parse_moves_file(MOVES)
    state = _opening()
    g = 0
    h = admissible_remaining(state)
    yield 0, state, g, h, None
    for index, action in enumerate(actions, start=1):
        h_before = h
        if action == ("deal",):
            cost = state.deal()
        else:
            src, dst, count = action
            cost = state.move(src, dst, count)
        g += cost
        h = admissible_remaining(state)
        yield index, state, g, h, (h_before, cost)


def test_replayed_135_matches_the_recorded_bytes_and_hash():
    raw = MOVES.read_bytes()
    assert hashlib.sha256(raw).hexdigest() in FILE_SHA256
    assert b"Corrected MW=135" in raw.splitlines()[0]
    actions = parse_moves_file(MOVES)
    assert action_path_hash(actions) == PATH_HASH
    assert len(actions) == 135
    assert sum(action == ("deal",) for action in actions) == 5
    end = _opening()
    assert replay_actions(end, actions) == 135
    assert end.is_solved()
    assert replayed_incumbent_cost("4925153") == 135
    assert replayed_incumbent_cost("other") is None
    assert has_verified_incumbent("4925153") is True
    spec = (ROOT / "spider_play_lab.spec").read_text(encoding="utf-8")
    assert "solutions/4925153_assisted_135.moves" in spec


def test_bound_stays_admissible_and_the_suffix_from_112_is_minimum():
    actions = parse_moves_file(MOVES)
    tight_index = None
    blocked_119 = None
    stock_empty = None
    for index, state, g, h, step in _walk():
        assert h <= 135 - g
        assert g == index
        if index == 0:
            assert h == 62
            assert stock_rows(state) == 5
        if step is not None:
            h_before, cost = step
            assert h_before <= cost + h
        if stock_rows(state) == 0 and stock_empty is None and index:
            stock_empty = (index, g, h)
        if g + h > 119 and blocked_119 is None and index:
            blocked_119 = (index, g, h)
        if h == 135 - g and tight_index is None and index:
            tight_index = index
            tight_state = state.clone()
            tight_g = g
            tight_h = h
    assert stock_empty == (58, 58, 59)
    assert blocked_119 == (66, 66, 54)
    assert proof_prune(66, 54, 119) is True
    assert proof_prune(0, 62, 135) is False
    assert tight_index == 112
    assert tight_g == 112
    assert tight_h == 23
    assert proof_prune(112, 23, 135) is True
    assert proof_prune(111, 23, 135) is False
    tail = tight_state.clone()
    assert replay_actions(tail, actions[112:]) == 23
    assert tail.is_solved()
    result = search_from_opening(
        tight_state,
        time_limit_s=3.0,
        max_unique=20,
        rss_abort_mb=1024,
        incumbent_cost=23,
    )
    assert result["ceiling_kind"] == "admissible_incumbent"
    assert result["cost_ceiling"] == 22
    assert result["solved"] is False
    assert result["proof"] is True
    assert result["lower_bound_prunes"] >= 1
    assert result["expanded"] == 0


def test_opening_campaign_searches_under_the_135_ceiling(tmp_path):
    from spider.opening_search import run_opening_campaign
    from spider.unattended_optimiser import OptimiserCampaign

    campaign = OptimiserCampaign(
        tmp_path / "camp",
        root=ROOT,
        dialog_directory=tmp_path / "dialog",
    )
    code = run_opening_campaign(
        campaign,
        {
            "deal_id": "4925153",
            "deal_path": str(DEAL),
            "cost_ceiling": 300,
        },
        {
            "unlimited": False,
            "campaign_duration_s": 30,
            "attempt_time_limit_s": 3,
            "requested_rss_mb": 512,
            "max_unique": 2,
        },
    )
    assert code == 0
    stored = campaign.campaign["opening_result"]
    assert stored["cost_ceiling"] == 134
    assert stored["ceiling_kind"] == "admissible_incumbent"
    assert stored["proof"] is False
    assert stored["solved"] is False
    activity = "\n".join(campaign.campaign["activity"])
    assert "Replayed incumbent 135 sets the proof ceiling to 134." in activity
    assert "This is not a proof." in activity
