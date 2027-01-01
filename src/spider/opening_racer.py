"""Race from the dealt cards for any legal finish.

The search follows one ordered line and backtracks. It keeps every legal
move, skips only the immediate undo of a move that changed nothing, and
does not prune with the admissible remainder. It does not read a stored
game and does not resume a best-first frontier. A win is not a minimum.
A position budget ends the race so a caller can try another search. A
non-positive time limit is not a deadline.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from random import Random
from typing import Callable, List, Optional, Sequence

from spider.engine import SpiderState
from spider.metrics import replay_actions
from spider.opening_finder import ceiling_after_found_game
from spider.opening_search import OPENING_CEILING
from spider.packed_state import pack_whole_game_identity
from spider.research_actions import (
    all_legal_actions,
    apply_action,
    capture_state,
    face_down_count,
    is_deal,
    restore_state,
    step_cost,
)

Action = tuple
ProgressFn = Callable[["RaceProgress"], None]
StopFn = Callable[[], Optional[str]]


@dataclass
class RaceProgress:
    nodes: int = 0
    depth: int = 0
    g: int = 0
    face_down: int = 0
    foundations: int = 0
    restarts: int = 0
    trimmed: bool = False


@dataclass
class _Frame:
    __slots__ = ("key", "g", "actions", "index", "snap", "action")

    key: bytes
    g: int
    actions: Optional[list]
    index: int
    snap: Optional[tuple]
    action: Optional[Action]


def _would_complete(state: SpiderState, src: int, dst: int, k: int) -> bool:
    run = state.columns[src].face_up[-k:]
    dest = state.columns[dst].face_up
    if not dest:
        return k == 13 and run[0].rank == 13
    combined = dest + run
    if len(combined) < 13:
        return False
    tail = combined[-13:]
    return tail[0].rank == 13 and SpiderState.is_movable_run(tail)


def _pure_undo(state: SpiderState, action: Action) -> bool:
    last = state.last_move
    if not last or last == ("deal",) or is_deal(action):
        return False
    if isinstance(last[0], str) or len(action) != 3:
        return False
    src_last, dst_last, k_last, flipped, removed = last
    src, dst, k = action
    return (
        src == dst_last
        and dst == src_last
        and k == k_last
        and not flipped
        and not removed
    )


def _race_rank(state: SpiderState, action: Action) -> tuple:
    """Lower is tried first. The tuple is an order, not a bound."""

    if is_deal(action):
        # A second deal in a row waits until a tableau move has been tried.
        if state.last_move == ("deal",):
            return (7, 1, 1, 1, 0, 0, 0)
        return (6, 1, 1, 1, 0, 0, 0)
    src, dst, k = action
    src_col = state.columns[src]
    dst_col = state.columns[dst]
    run = src_col.face_up[-k:]
    head = run[0]
    top = dst_col.top()
    uncovers = len(src_col.face_up) == k and bool(src_col.face_down)
    peels = bool(src_col.face_down) and k < len(src_col.face_up)
    empties_source = len(src_col.face_up) == k and not src_col.face_down
    join_break = False
    if k < len(src_col.face_up):
        under = src_col.face_up[-k - 1]
        join_break = under.suit == head.suit and under.rank == head.rank + 1
    same = (
        top is not None
        and top.suit == head.suit
        and top.rank == head.rank + 1
    )
    if _would_complete(state, src, dst, k):
        klass = 0
    elif uncovers:
        klass = 1
    elif peels and not join_break:
        klass = 2
    elif same and not join_break:
        klass = 3
    elif peels or (empties_source and top is not None and not join_break):
        klass = 4
    elif top is None and head.rank == 13 and not join_break:
        klass = 4
    elif not join_break and top is not None and not same:
        klass = 5
    else:
        klass = 5
    return (
        klass,
        0 if uncovers else 1,
        0 if peels else 1,
        0 if same else 1,
        0 if not join_break else 1,
        -int(k),
        int(src),
        int(dst),
    )


def _ordered_actions(state: SpiderState, rng: Random) -> List[Action]:
    ranked = []
    for action in all_legal_actions(state):
        if _pure_undo(state, action):
            continue
        ranked.append((_race_rank(state, action), rng.randrange(1_000_003), action))
    ranked.sort()
    return [action for _rank, _noise, action in ranked]


def _result(
    *,
    stop_reason: str,
    nodes: int,
    solved: bool,
    solution_g: Optional[int],
    actions: Sequence[Action],
    replayed_cost: Optional[int],
    cost_ceiling: Optional[int],
) -> dict:
    found_ceiling = None if solution_g is None else int(solution_g) - 1
    if solved and solution_g is not None:
        proof_ceiling = ceiling_after_found_game(int(solution_g), replayed_cost)
        if replayed_cost is not None and int(replayed_cost) - 1 <= found_ceiling:
            kind = "replayed_incumbent"
        else:
            kind = "found_game"
    elif replayed_cost is not None:
        proof_ceiling = int(replayed_cost) - 1
        kind = "replayed_incumbent"
    else:
        proof_ceiling = None
        kind = "none"
    return {
        "stop_reason": stop_reason,
        "unique": int(nodes),
        "expanded": int(nodes),
        "solved": bool(solved),
        "solution_g": None if solution_g is None else int(solution_g),
        "solution_actions": list(actions) if solved else [],
        "replay_ok": bool(solved),
        "proof": False,
        "found_ceiling": found_ceiling,
        "proof_ceiling": proof_ceiling,
        "ceiling_kind": kind,
        "replayed_cost": None if replayed_cost is None else int(replayed_cost),
        "search_ceiling": cost_ceiling,
        "search_ceiling_kind": "none" if cost_ceiling is None else "hard_path_cap",
        "method": "race",
    }


def _accept_path(opening: SpiderState, actions: Sequence[Action], g: int) -> bool:
    trial = opening.clone()
    try:
        cost = int(replay_actions(trial, list(actions)))
    except ValueError:
        return False
    return bool(trial.is_solved() and cost == int(g))


def race_from_opening(
    opening: SpiderState,
    *,
    time_limit_s: float,
    max_nodes: int,
    rss_abort_mb: float = 0.0,
    cost_ceiling: int = OPENING_CEILING,
    replayed_cost: Optional[int] = None,
    seed: int = 0,
    should_stop: Optional[StopFn] = None,
    progress: Optional[ProgressFn] = None,
) -> dict:
    """Follow ordered lines from the opening until one finishes or the budget ends.

    ``time_limit_s <= 0`` does not install a deadline. ``max_nodes`` counts
    positions whose moves are generated. Exhausting every line under the
    hard path cap reports ``complete``. Hitting ``max_nodes`` reports
    ``fallback`` and is not a claim that no game exists.
    """

    ceiling = None if cost_ceiling is None else int(cost_ceiling)
    limit = max(1, int(max_nodes))
    deadline = None
    if float(time_limit_s) > 0:
        deadline = time.perf_counter() + float(time_limit_s)
    dead: dict[bytes, int] = {}
    dead_cap = 300_000
    nodes = 0
    restarts = 0
    per_cap = min(8_000, limit)
    root_order = _ordered_actions(opening, Random(int(seed)))
    trimmed = False

    def halted() -> Optional[str]:
        if should_stop is not None:
            reason = should_stop()
            if reason:
                return str(reason)
        if deadline is not None and time.perf_counter() >= deadline:
            return "time limit"
        return None

    def note(state: SpiderState, g: int, depth: int) -> None:
        if progress is None:
            return
        progress(
            RaceProgress(
                nodes=nodes,
                depth=depth,
                g=g,
                face_down=face_down_count(state),
                foundations=len(state.foundations),
                restarts=restarts,
                trimmed=trimmed,
            )
        )

    def remember_failure(key: bytes, g: int) -> None:
        nonlocal trimmed
        previous = dead.get(key)
        if previous is not None and previous <= g:
            return
        if len(dead) >= dead_cap and key not in dead:
            dead.clear()
            trimmed = True
        dead[key] = int(g)

    def failed(key: bytes, g: int) -> bool:
        previous = dead.get(key)
        if previous is None:
            return False
        if ceiling is None:
            return True
        return int(g) >= int(previous)

    def consider_memory() -> None:
        nonlocal trimmed
        if float(rss_abort_mb) <= 0 or (nodes & 2047) != 0:
            return
        from spider.research_actions import rss_mb, working_set_mb

        rss = working_set_mb()
        if rss is None:
            rss = rss_mb()
        if rss is None or float(rss) < float(rss_abort_mb):
            return
        if dead:
            dead.clear()
            trimmed = True
        import gc

        from spider.research_actions import release_unused_working_set

        gc.collect()
        release_unused_working_set()

    if opening.is_solved():
        return _result(
            stop_reason="solved",
            nodes=0,
            solved=True,
            solution_g=0,
            actions=[],
            replayed_cost=replayed_cost,
            cost_ceiling=ceiling,
        )
    if not root_order:
        return _result(
            stop_reason="complete",
            nodes=0,
            solved=False,
            solution_g=None,
            actions=[],
            replayed_cost=replayed_cost,
            cost_ceiling=ceiling,
        )

    def dive(forced: Action, rng: Random, budget: int) -> str:
        nonlocal nodes
        state = opening.clone()
        cost = step_cost(state, forced)
        if ceiling is not None and cost > ceiling:
            return "exhausted"
        apply_action(state, forced)
        g = int(cost)
        if state.is_solved():
            if _accept_path(opening, [forced], g):
                dive.path = [forced]
                dive.g = g
                return "solved"
            return "exhausted"
        key = pack_whole_game_identity(state)
        if failed(key, g):
            return "exhausted"
        stack = [
            _Frame(
                key=key,
                g=g,
                actions=None,
                index=0,
                snap=None,
                action=forced,
            )
        ]
        on_path = {key}
        spins = 0

        while stack:
            spins += 1
            if (spins & 63) == 0:
                reason = halted()
                if reason:
                    dive.halt = reason
                    return "halt"
            if nodes >= budget:
                return "budget"
            frame = stack[-1]
            if frame.actions is None:
                nodes += 1
                note(state, frame.g, len(stack))
                consider_memory()
                if nodes >= budget:
                    return "budget"
                frame.actions = []
                for action in _ordered_actions(state, rng):
                    step = step_cost(state, action)
                    if ceiling is None or frame.g + step <= ceiling:
                        frame.actions.append(action)
                frame.index = 0
            if frame.index >= len(frame.actions):
                remember_failure(frame.key, frame.g)
                stack.pop()
                on_path.discard(frame.key)
                if frame.snap is not None:
                    restore_state(state, frame.snap)
                continue
            action = frame.actions[frame.index]
            frame.index += 1
            step = step_cost(state, action)
            snap = capture_state(state, action)
            apply_action(state, action)
            child_g = frame.g + step
            if state.is_solved():
                path = [item.action for item in stack] + [action]
                if _accept_path(opening, path, child_g):
                    dive.path = path
                    dive.g = child_g
                    return "solved"
                restore_state(state, snap)
                continue
            child_key = pack_whole_game_identity(state)
            if child_key in on_path or failed(child_key, child_g):
                restore_state(state, snap)
                continue
            stack.append(
                _Frame(
                    key=child_key,
                    g=child_g,
                    actions=None,
                    index=0,
                    snap=snap,
                    action=action,
                )
            )
            on_path.add(child_key)
        return "exhausted"

    dive.path = []
    dive.g = 0
    dive.halt = None
    width = len(root_order)
    exhausted_root = [False] * width

    def next_slot() -> Optional[int]:
        # Stay on the first ordered opening move. Every fifth restart
        # tries one other opening move, so a dead first line is not the
        # only line.
        if not exhausted_root[0] and restarts % 5 != 4:
            return 0
        for offset in range(width):
            slot = (restarts + offset) % width
            if not exhausted_root[slot]:
                return slot
        return None

    while nodes < limit:
        reason = halted()
        if reason:
            return _result(
                stop_reason=reason,
                nodes=nodes,
                solved=False,
                solution_g=None,
                actions=[],
                replayed_cost=replayed_cost,
                cost_ceiling=ceiling,
            )
        slot = next_slot()
        if slot is None:
            return _result(
                stop_reason="complete",
                nodes=nodes,
                solved=False,
                solution_g=None,
                actions=[],
                replayed_cost=replayed_cost,
                cost_ceiling=ceiling,
            )
        restarts += 1
        before = nodes
        dive_limit = min(limit, before + max(1, per_cap))
        outcome = dive(root_order[slot], Random(int(seed) + restarts), dive_limit)
        if outcome == "solved":
            return _result(
                stop_reason="solved",
                nodes=nodes,
                solved=True,
                solution_g=int(dive.g),
                actions=list(dive.path),
                replayed_cost=replayed_cost,
                cost_ceiling=ceiling,
            )
        if outcome == "halt":
            return _result(
                stop_reason=str(dive.halt or "stop"),
                nodes=nodes,
                solved=False,
                solution_g=None,
                actions=[],
                replayed_cost=replayed_cost,
                cost_ceiling=ceiling,
            )
        if outcome == "exhausted":
            exhausted_root[slot] = True
        if restarts % width == 0:
            per_cap = min(limit, max(per_cap * 2, per_cap + 1))
        if nodes >= limit:
            break

    return _result(
        stop_reason="fallback",
        nodes=nodes,
        solved=False,
        solution_g=None,
        actions=[],
        replayed_cost=replayed_cost,
        cost_ceiling=ceiling,
    )
