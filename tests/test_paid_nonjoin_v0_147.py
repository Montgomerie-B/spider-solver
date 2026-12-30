"""Deal 4925153 owes one paid non-join inside its pure suit-join closure.

Same-suit joins, deals, and free empty-column moves reach 4274 positions
and none of them is solved. The admissible remainder is 62 at the opening.
Prefix 57 of the replayed 135 is outside the closure and stays at 51.
"""

from __future__ import annotations

import sys
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spider.assembly_lower_bound import known_stock_remaining
from spider.deal import load_deal
from spider.engine import SpiderState
from spider.human_strategy.evaluation import admissible_remaining
from spider.metrics import parse_moves_file
from spider.packed_state import pack_state
from spider.paid_nonjoin import is_closure_action, paid_nonjoin_bump, pure_join_closure

DEAL = ROOT / "deals" / "4925153.txt"
ROUTES = (
    ROOT / "solutions" / "4925153_assisted_135.moves",
    ROOT / "solutions" / "4925153_canonical.moves",
    ROOT / "solutions" / "4925153_autonomous_185.moves",
)


def _opening() -> SpiderState:
    return SpiderState.from_cards(load_deal(DEAL))


def _apply(state: SpiderState, action: tuple) -> tuple[SpiderState, int]:
    nxt = state.clone()
    if action == ("deal",):
        return nxt, nxt.deal()
    src, dst, count = action
    return nxt, nxt.move(src, dst, count)


def test_pure_join_closure_is_finite_unsolved_and_forces_one_paid_move():
    opening = _opening()
    keys = pure_join_closure()
    assert pack_state(opening) in keys
    assert len(keys) == 4274
    assert paid_nonjoin_bump(opening) == 1
    assert admissible_remaining(opening) == 62
    assert known_stock_remaining(opening) == 62

    seen = {pack_state(opening)}
    queue = deque([opening])
    joins = 0
    deals = 0
    offsuit = None
    while queue:
        state = queue.popleft()
        assert state.is_solved() is False
        assert state.foundations == []
        for action in state.enumerate_legal_actions():
            nxt, _cost = _apply(state, action)
            key = pack_state(nxt)
            if is_closure_action(state, action):
                assert key in keys
                if action == ("deal",):
                    deals += 1
                elif key not in seen:
                    joins += 1
                if key not in seen:
                    seen.add(key)
                    queue.append(nxt)
            elif offsuit is None:
                offsuit = nxt
                assert key not in keys
                assert paid_nonjoin_bump(nxt) == 0
    assert seen == keys
    assert deals > 0
    assert joins > 0
    assert offsuit is not None


def test_closure_edges_do_not_exceed_the_successor_bound():
    opening = _opening()
    queue = deque([opening])
    seen = {pack_state(opening)}
    while queue:
        state = queue.popleft()
        parent = admissible_remaining(state)
        for action in state.enumerate_legal_actions():
            nxt, cost = _apply(state, action)
            assert parent <= cost + admissible_remaining(nxt)
            key = pack_state(nxt)
            if is_closure_action(state, action) and key not in seen:
                seen.add(key)
                queue.append(nxt)
    assert len(seen) == 4274


def test_replayed_routes_keep_the_bump_inside_the_true_cost():
    opening = _opening()
    for path in ROUTES:
        actions = parse_moves_file(path)
        state = opening.clone()
        total = 0
        costs = []
        scratch = opening.clone()
        for action in actions:
            _nxt, cost = _apply(scratch, action)
            scratch = _nxt
            costs.append(cost)
            total += cost
        assert scratch.is_solved()
        g = 0
        bumped = []
        for index, (action, cost) in enumerate(zip(actions, costs)):
            h = admissible_remaining(state)
            assert h <= total - g
            if paid_nonjoin_bump(state):
                bumped.append(index)
            nxt, _cost = _apply(state, action)
            h_after = admissible_remaining(nxt)
            assert h <= cost + h_after
            state = nxt
            g += cost
        assert bumped
        assert bumped[0] == 0
        assert max(bumped) < 57
    state = opening.clone()
    actions = parse_moves_file(ROUTES[0])
    for index, action in enumerate(actions):
        if index == 57:
            break
        nxt, _cost = _apply(state, action)
        state = nxt
    assert paid_nonjoin_bump(state) == 0
    assert admissible_remaining(state) == 51
