"""Deal 4925153 owes two paid non-joins before a foundation.

Same-suit joins, deals, and free empty-column moves reach 4274 positions
and none of them is solved. One paid non-join, then those same moves,
reaches 234053 further positions and still no foundation. The charge is
2 on the closure and 1 on that larger set. With the tight residual the
opening remainder is 65. Prefix 57 of the replayed 135 is outside both
sets and stays at 51.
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
from spider.paid_nonjoin import (
    is_closure_action,
    one_nonjoin_region,
    paid_nonjoin_bump,
    pure_join_closure,
)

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


def _join_gap(state: SpiderState) -> int:
    """Join residue minus the reveal residue. Negative would double-count."""

    from spider.assembly_lower_bound import (
        assembly_lb,
        known_stock_assembly_detail,
        stock_rows,
    )
    from spider.planner.lower_bounds import compute_solution_lower_bound

    base = compute_solution_lower_bound(state)
    deals = int(base.remaining_deals)
    reveal = max(0, int(base.h_admissible) - deals)
    if stock_rows(state) == 0:
        return int(assembly_lb(state)) - reveal
    detail = known_stock_assembly_detail(state)
    assert detail["active"] is True
    return int(detail["extra_tableau"]) - reveal


def test_pure_join_closure_is_finite_unsolved_and_forces_two_paid_moves():
    opening = _opening()
    keys = pure_join_closure()
    assert pack_state(opening) in keys
    assert len(keys) == 4274
    assert paid_nonjoin_bump(opening) == 2
    assert admissible_remaining(opening) == 65
    assert known_stock_remaining(opening) == 65

    seen = {pack_state(opening)}
    queue = deque([opening])
    joins = 0
    deals = 0
    offsuit = None
    while queue:
        state = queue.popleft()
        assert state.is_solved() is False
        assert state.foundations == []
        assert _join_gap(state) >= 0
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
                assert paid_nonjoin_bump(nxt) == 1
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


def test_one_nonjoin_region_matches_the_exhausted_search():
    opening = _opening()
    closure = pure_join_closure()
    recorded = one_nonjoin_region()
    assert len(recorded) == 234053
    assert recorded.isdisjoint(closure)
    spec = (ROOT / "spider_play_lab.spec").read_text(encoding="utf-8")
    assert "deals/4925153_one_nonjoin.packs" in spec

    seeds: dict[bytes, SpiderState] = {}
    visited = {pack_state(opening)}
    queue = deque([opening])
    while queue:
        state = queue.popleft()
        for action in state.enumerate_legal_actions():
            nxt, _cost = _apply(state, action)
            key = pack_state(nxt)
            if is_closure_action(state, action):
                assert key in closure
                if key not in visited:
                    visited.add(key)
                    queue.append(nxt)
            elif key not in closure and key not in seeds:
                seeds[key] = nxt
    assert visited == closure
    explored = set(closure)
    explored.update(seeds)
    walk = deque(seeds.values())
    while walk:
        state = walk.popleft()
        assert state.foundations == []
        assert state.is_solved() is False
        assert _tableau_cards(state) == 104
        assert _join_gap(state) >= 0
        assert paid_nonjoin_bump(state) == 1
        for action in state.enumerate_legal_actions():
            if not is_closure_action(state, action):
                continue
            nxt, _cost = _apply(state, action)
            key = pack_state(nxt)
            if key in explored:
                continue
            explored.add(key)
            walk.append(nxt)
    assert explored - closure == recorded


def _tableau_cards(state: SpiderState) -> int:
    total = len(state.stock)
    for column in state.columns:
        total += len(column.face_down) + len(column.face_up)
    return total
