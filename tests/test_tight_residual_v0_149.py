"""The opening bound was short by four on its finite tight component.

Four slack closures reach 1184, 5052, 17713, and 56045 positions. Each
leaves with at least one point of slack and none contains a solved
position, so the opening gains 4. Free moves in the outer two closures
stay inside the proof. Prefix 57 of the replayed 135 stays at 51.
"""

from __future__ import annotations

import sys
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spider.deal import load_deal
from spider.engine import SpiderState
from spider.human_strategy.evaluation import admissible_remaining
from spider.metrics import parse_moves_file
from spider.packed_state import pack_state
from spider.tight_residual import tight_residual, tight_residual_table

DEAL = ROOT / "deals" / "4925153.txt"
MOVES = ROOT / "solutions" / "4925153_assisted_135.moves"


def _apply(state: SpiderState, action: tuple) -> tuple[SpiderState, int]:
    nxt = state.clone()
    if action == ("deal",):
        return nxt, nxt.deal()
    src, dst, count = action
    return nxt, nxt.move(src, dst, count)


def _layer(seeds: list[SpiderState], bonus: dict[bytes, int], base_of: dict[bytes, int]):
    def base(state: SpiderState) -> int:
        key = pack_state(state)
        cached = base_of.get(key)
        if cached is None:
            cached = admissible_remaining(state) - tight_residual(state)
            base_of[key] = cached
        return cached

    queue = deque(seeds)
    seen = {pack_state(state) for state in seeds}
    states = {pack_state(state): state for state in seeds}
    zero = 0
    leave = None
    solved = 0
    while queue:
        state = queue.popleft()
        if state.is_solved():
            solved += 1
        height = base(state) + bonus.get(pack_state(state), 0)
        for action in state.enumerate_legal_actions():
            child, cost = _apply(state, action)
            slack = cost + base(child) + bonus.get(pack_state(child), 0) - height
            assert slack >= 0
            if slack == 0:
                if cost == 0:
                    zero += 1
                key = pack_state(child)
                if key not in seen:
                    seen.add(key)
                    states[key] = child
                    queue.append(child)
            elif leave is None or slack < leave:
                leave = slack
    return states, zero, leave, solved


def test_tight_residual_matches_the_four_slack_closures():
    opening = SpiderState.from_cards(load_deal(DEAL))
    assert tight_residual(opening) == 4
    assert admissible_remaining(opening) == 67
    recorded = tight_residual_table()
    assert len(recorded) == 56045
    assert set(recorded.values()) <= {1, 2, 3, 4}
    spec = (ROOT / "spider_play_lab.spec").read_text(encoding="utf-8")
    assert "deals/4925153_tight_residual.packs" in spec

    bonus: dict[bytes, int] = {}
    base_of: dict[bytes, int] = {}
    seeds = [opening]
    free_edges = []
    for _round in range(4):
        states, zero, leave, solved = _layer(seeds, bonus, base_of)
        assert solved == 0
        assert leave is not None and leave >= 1
        free_edges.append(zero)
        for key in states:
            bonus[key] = bonus.get(key, 0) + 1
        seeds = list(states.values())
    assert free_edges == [0, 0, 20, 618]
    assert bonus == recorded
    assert sum(value == 4 for value in bonus.values()) == 1184
    assert sum(value == 3 for value in bonus.values()) == 3868
    assert sum(value == 2 for value in bonus.values()) == 12661
    assert sum(value == 1 for value in bonus.values()) == 38332

    state = opening.clone()
    actions = parse_moves_file(MOVES)
    for index, action in enumerate(actions):
        if index == 57:
            break
        state, _cost = _apply(state, action)
    assert tight_residual(state) == 0
    assert admissible_remaining(state) == 51
