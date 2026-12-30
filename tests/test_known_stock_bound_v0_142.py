"""Known-stock remainder on a full deal. Partial fixtures stay on the old bound."""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spider.assembly_lower_bound import (
    known_stock_assembly_detail,
    known_stock_remaining,
    remainder_is_complete,
    stock_empty_assembly_h,
)
from spider.cards import Card
from spider.deal import load_deal
from spider.engine import Column, SpiderState
from spider.human_strategy.evaluation import admissible_remaining
from spider.human_strategy.incumbent import proof_prune
from spider.metrics import parse_moves_file
from spider.planner.lower_bounds import compute_solution_lower_bound
from spider.research_actions import stock_rows

DEAL = ROOT / "deals" / "4925153.txt"
ROUTES = (
    ("172", ROOT / "solutions" / "4925153_canonical.moves", 172, 152, 150, 18),
    ("185", ROOT / "solutions" / "4925153_autonomous_185.moves", 185, 138, 134, 42),
    ("158", ROOT / "docs/research/autonomous_solve_campaign/4925153_cold_158.moves", 158, 58, 58, 59),
    (
        "157",
        ROOT / "docs/research/incumbent_suffix_optimisation/4925153_assisted_157.moves",
        157,
        58,
        58,
        59,
    ),
)


def _opening() -> SpiderState:
    return SpiderState.from_cards(load_deal(DEAL))


def _incomplete() -> SpiderState:
    specs = {
        0: "6h",
        1: "7h",
        2: "ks",
        3: "qd",
        4: "jc",
        5: "10s",
        6: "9d",
        7: "8c",
        8: "5s",
        9: "4d",
    }
    columns = [Column([], [Card.parse(specs[index])]) for index in range(10)]
    stock = [Card.parse(token) for token in "9c 2s 4c 3s 2d 5d 4h 3c ah 2c".split()]
    return SpiderState(columns, stock, [])


def _old_h(state: SpiderState) -> int:
    bound = int(compute_solution_lower_bound(state).h_admissible)
    if stock_rows(state) == 0:
        bound = max(bound, int(stock_empty_assembly_h(state, 0)))
    return bound


def _replay(path: Path, opening: SpiderState):
    actions = parse_moves_file(path)
    state = opening.clone()
    g = 0
    yield 0, state.clone(), g
    for index, action in enumerate(actions, start=1):
        if action == ("deal",):
            g += int(state.deal())
        else:
            src, dst, count = action
            g += int(state.move(src, dst, count))
        yield index, state.clone(), g


def test_full_deal_opening_adds_the_known_stock_residue():
    opening = _opening()
    detail = known_stock_assembly_detail(opening)
    assert remainder_is_complete(opening) is True
    assert int(compute_solution_lower_bound(opening).h_admissible) == 5
    assert stock_empty_assembly_h(opening, 0) == 0
    assert detail["active"] is True
    assert detail["defined"] is True
    assert detail["join_actions"] == 96
    assert detail["dealt_stock_cards"] == 50
    assert detail["extra_tableau"] == 46
    for suit in "shdc":
        assert detail["by_suit"][suit] == {
            "m": 2,
            "u": 26,
            "suit_lb": 24,
            "feasible": True,
        }
    assert known_stock_remaining(opening) == 51
    assert admissible_remaining(opening) == 51
    assert "stock_rows(state) == 0" in inspect.getsource(admissible_remaining)
    # An opening-like residue of 51 cannot beat a verified 172 once g reaches 121.
    # The old deal-and-reveal figure of 5 still can.
    assert proof_prune(120, 51, 172) is False
    assert proof_prune(121, 51, 172) is True
    assert proof_prune(121, 5, 172) is False


def test_incomplete_stock_does_not_activate_the_known_stock_term():
    state = _incomplete()
    detail = known_stock_assembly_detail(state)
    base = int(compute_solution_lower_bound(state).h_admissible)
    assert stock_rows(state) > 0
    assert remainder_is_complete(state) is False
    assert detail["active"] is False
    assert stock_empty_assembly_h(state, 0) == 0
    assert known_stock_remaining(state) == base
    assert admissible_remaining(state) == base


@pytest.mark.parametrize(
    ("label", "path", "total", "empty_index", "empty_g", "empty_h"),
    ROUTES,
)
def test_verified_route_stays_admissible(label, path, total, empty_index, empty_g, empty_h):
    opening = _opening()
    seen_empty = False
    tighter_while_stocked = False
    for index, state, g in _replay(path, opening):
        remain = total - g
        current = int(admissible_remaining(state))
        known = int(known_stock_remaining(state))
        previous = _old_h(state)
        assert current <= remain, (label, index, g, current, remain)
        assert known <= remain, (label, index, g, known, remain)
        assert current == known
        if stock_rows(state) == 0:
            if not seen_empty:
                assert (index, g, current) == (empty_index, empty_g, empty_h)
                seen_empty = True
            assert current == previous
        else:
            assert current >= previous
            if current > previous:
                tighter_while_stocked = True
    assert seen_empty is True
    assert tighter_while_stocked is True
    assert g == total
    assert state.is_solved()
