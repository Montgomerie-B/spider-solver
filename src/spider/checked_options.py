"""Order legal actions by a checked one-step continuation.

Every action is returned. The measured child cost plus the admissible
remainder decides the order. This is not a proof prune and it does not
delete a legal move.
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from spider.engine import SpiderState
from spider.human_strategy.evaluation import admissible_remaining
from spider.metrics import Action
from spider.research_actions import apply_action, step_cost


def order_by_checked_options(state: SpiderState, actions: Sequence[Action]) -> List[Action]:
    """Stable order: lowest measured f first. The input set is preserved."""

    if len(actions) < 2:
        return list(actions)
    scored: List[Tuple[int, int, int, Action]] = []
    for index, action in enumerate(actions):
        child = state.clone()
        try:
            cost = int(apply_action(child, action))
            future = int(admissible_remaining(child))
        except Exception:
            cost = int(step_cost(state, action))
            future = 10**6
        scored.append((cost + future, cost, index, action))
    scored.sort()
    return [item[3] for item in scored]
