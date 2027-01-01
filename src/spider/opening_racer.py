"""Race from the dealt cards for any legal finish.

The race keeps a small band of positions and extends the ones with fewer
cards still buried. A move that turns a card or finishes a suit comes
first. Otherwise it plays the first move of a sequence of up to five
that does that, or one deal when that row makes such a move possible.
A same-suit shuffle that sets nothing up is not played while one of
those lines exists. A second deal waits until a tableau move has been
played. The race does not prune with the admissible remainder, does not
read a stored game, and does not resume a best-first frontier. If no
such line is visible, the race stops so the caller can try another
search. That stop is not a claim that no game exists. A win is not a
minimum. A position budget ends the race the same way. A non-positive
time limit is not a deadline.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, List, Optional, Sequence, Tuple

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
BEAM_WIDTH = 80
PROBE_DEPTHS = (1, 3, 5)


@dataclass
class RaceProgress:
    nodes: int = 0
    depth: int = 0
    g: int = 0
    face_down: int = 0
    foundations: int = 0
    restarts: int = 0
    trimmed: bool = False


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


def _turns(state: SpiderState, action: Action) -> bool:
    if is_deal(action) or len(action) != 3:
        return False
    src, _dst, k = action
    column = state.columns[src]
    return len(column.face_up) == k and bool(column.face_down)


def _direct(state: SpiderState, action: Action) -> bool:
    if is_deal(action) or len(action) != 3:
        return False
    src, dst, k = action
    return _turns(state, action) or _would_complete(state, src, dst, k)


def _has_direct(state: SpiderState) -> bool:
    return any(_direct(state, action) for action in all_legal_actions(state))


def _bonds(state: SpiderState) -> int:
    total = 0
    for column in state.columns:
        face_up = column.face_up
        for index in range(len(face_up) - 1):
            left = face_up[index]
            right = face_up[index + 1]
            if left.suit == right.suit and left.rank == right.rank + 1:
                total += 1
    return total


def _sequence_heads(state: SpiderState, depth: int) -> List[Action]:
    """First moves of tableau sequences that turn a card or finish a suit.

    ``depth`` counts the moves in the sequence, including the turn. A
    depth of 1 is the turn itself and is handled by the caller.
    """

    if depth <= 1:
        return []
    heads: List[Action] = []
    seen = set()
    queue: Deque[Tuple[SpiderState, int, Optional[Action]]] = deque()
    queue.append((state.clone(), 0, None))
    steps = 0
    # A turn five moves out sits behind a few hundred quiet positions.
    while queue and steps < 400 and len(heads) < 6:
        current, distance, head = queue.popleft()
        if distance >= depth:
            continue
        steps += 1
        for action in all_legal_actions(current):
            if is_deal(action) or _pure_undo(current, action):
                continue
            if _direct(current, action):
                if head is not None and head not in heads:
                    heads.append(head)
                continue
            if distance + 1 >= depth:
                continue
            snap = capture_state(current, action)
            apply_action(current, action)
            key = tuple(
                tuple((card.suit, card.rank) for card in column.face_up)
                for column in current.columns
            )
            if key not in seen and len(seen) < 700:
                seen.add(key)
                queue.append((current.clone(), distance + 1, head or action))
            restore_state(current, snap)
            if len(heads) >= 6:
                break
    return heads


def _progress_options(state: SpiderState, depth: int) -> List[Action]:
    """Moves worth playing before a shuffle.

    Direct turns and suit completions come first. A move that makes one
    of those legal on the next ply is next. A longer sequence is used
    only when ``depth`` allows it. A deal is played when the row it
    places makes one of those sequences legal, and not while the tableau
    can still do that work itself.
    """

    legal = [action for action in all_legal_actions(state) if not _pure_undo(state, action)]
    direct = [action for action in legal if _direct(state, action)]
    if direct:
        return direct
    enabled: List[Action] = []
    for action in legal:
        if is_deal(action):
            continue
        snap = capture_state(state, action)
        apply_action(state, action)
        useful = _has_direct(state)
        restore_state(state, snap)
        if useful:
            enabled.append(action)
    if enabled:
        return enabled
    if depth >= 3:
        heads = _sequence_heads(state, depth)
        if heads:
            return heads
    if state.last_move == ("deal",) or not any(is_deal(action) for action in legal):
        return []
    snap = capture_state(state, ("deal",))
    apply_action(state, ("deal",))
    unlocks = _has_direct(state) or (depth >= 3 and bool(_sequence_heads(state, depth)))
    restore_state(state, snap)
    if unlocks:
        return [("deal",)]
    return []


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
    """Follow turns and short setups until one line finishes or the budget ends.

    ``time_limit_s <= 0`` does not install a deadline. ``max_nodes`` counts
    positions whose moves are generated. Hitting ``max_nodes`` reports
    ``fallback`` and is not a claim that no game exists. ``seed`` keeps the
    caller contract. The band order does not use it.
    """

    del seed
    ceiling = None if cost_ceiling is None else int(cost_ceiling)
    limit = max(1, int(max_nodes))
    deadline = None
    if float(time_limit_s) > 0:
        deadline = time.perf_counter() + float(time_limit_s)
    seen: dict[bytes, int] = {}
    nodes = 0
    trimmed = False
    width = BEAM_WIDTH
    probe_index = 0
    root = opening.clone()
    band: List[Tuple] = [(
        face_down_count(root),
        -len(root.foundations),
        -_bonds(root),
        -len(root.stock),
        0,
        0,
        root,
        tuple(),
    )]
    seen[pack_whole_game_identity(root)] = 0
    sequence = 1
    best_fd = face_down_count(root)
    quiet_rounds = 0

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
                restarts=PROBE_DEPTHS[probe_index],
                trimmed=trimmed,
            )
        )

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
        if seen:
            seen.clear()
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

    while band and nodes < limit:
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
        depth = PROBE_DEPTHS[probe_index]
        nxt: List[Tuple] = []
        round_best = best_fd
        for _fd, _nf, _nb, _ns, g, _seq, state, actions in band:
            if nodes >= limit:
                break
            nodes += 1
            note(state, g, len(actions))
            consider_memory()
            if state.is_solved():
                if _accept_path(opening, actions, g):
                    return _result(
                        stop_reason="solved",
                        nodes=nodes,
                        solved=True,
                        solution_g=int(g),
                        actions=list(actions),
                        replayed_cost=replayed_cost,
                        cost_ceiling=ceiling,
                    )
                continue
            for action in _progress_options(state, depth):
                step = step_cost(state, action)
                child_g = int(g) + int(step)
                if ceiling is not None and child_g > ceiling:
                    continue
                child = state.clone()
                apply_action(child, action)
                path = actions + (action,)
                if child.is_solved():
                    if _accept_path(opening, path, child_g):
                        return _result(
                            stop_reason="solved",
                            nodes=nodes,
                            solved=True,
                            solution_g=child_g,
                            actions=list(path),
                            replayed_cost=replayed_cost,
                            cost_ceiling=ceiling,
                        )
                    continue
                key = pack_whole_game_identity(child)
                previous = seen.get(key)
                if previous is not None and previous <= child_g:
                    continue
                seen[key] = child_g
                child_fd = face_down_count(child)
                if child_fd < round_best:
                    round_best = child_fd
                nxt.append((
                    child_fd,
                    -len(child.foundations),
                    -_bonds(child),
                    -len(child.stock),
                    child_g,
                    sequence,
                    child,
                    path,
                ))
                sequence += 1
        if nodes >= limit:
            break
        if not nxt:
            if probe_index + 1 < len(PROBE_DEPTHS):
                probe_index += 1
                continue
            return _result(
                stop_reason="fallback",
                nodes=nodes,
                solved=False,
                solution_g=None,
                actions=[],
                replayed_cost=replayed_cost,
                cost_ceiling=ceiling,
            )
        nxt.sort(key=lambda item: item[:6])
        band = nxt[:width]
        if round_best < best_fd:
            best_fd = round_best
            quiet_rounds = 0
        else:
            quiet_rounds += 1
            if quiet_rounds >= 6:
                width = min(160, width * 2)
                quiet_rounds = 0
        top = band[0]
        note(top[6], top[4], len(top[7]))

    return _result(
        stop_reason="fallback",
        nodes=nodes,
        solved=False,
        solution_g=None,
        actions=[],
        replayed_cost=replayed_cost,
        cost_ceiling=ceiling,
    )
