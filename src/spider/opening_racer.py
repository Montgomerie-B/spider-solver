"""Race from the dealt cards for any legal finish.

The race keeps a small band of positions. Removing a suit comes first.
Lengthening the longest same-suit run comes ahead of uncovering another
card, because a peel that never builds a run cannot finish the deal.
A move that turns a card is still played, and so is the one setup move
that makes a turn legal. A same-suit join that does not lengthen the
longest run is played when it builds a run of three or more, and also
when the card a built run needs is not buried. Uncovering that card is
played only when the move exposes it, turns its column, or leaves a
card that can itself move. A run of four or more that is sitting under
a shorter foreign pile is uncovered before that pile is built on.
When a run of eight or more is covered and its home is covered too,
the card on that home is moved first, so a shorter pile does not take it.
One deal is played when the row continues a suit, or brings a card a
built run is waiting for, and no build or turn remains.
A row that lands on nothing is left in the stock while a tableau move
remains. A second deal waits for a tableau move. The band keeps lines
that lengthen a run and lines that uncover cards. A repeated position
keeps the shorter line. The race does not prune with
the admissible remainder, does not read a stored game, and does not
resume a best-first frontier. If no such line is visible, the race stops
so the caller can try another search. That stop is not a claim that no
game exists. A win is not a minimum. A position budget ends the race the
same way. A non-positive time limit is not a deadline.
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
    longest_run: int = 0
    bonds: int = 0
    stock: int = 0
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


def _top_run(face_up) -> int:
    """Same-suit descending cards sitting on top of one column."""

    if not face_up:
        return 0
    length = 1
    index = len(face_up) - 1
    while index > 0:
        lower = face_up[index]
        upper = face_up[index - 1]
        if upper.suit != lower.suit or upper.rank != lower.rank + 1:
            break
        length += 1
        index -= 1
    return length


def _max_run(state: SpiderState) -> int:
    return max(_top_run(column.face_up) for column in state.columns)


def _splits_run(state: SpiderState, src: int, k: int) -> bool:
    face = state.columns[src].face_up
    if k >= len(face):
        return False
    kept = face[-k - 1]
    moved = face[-k]
    return kept.suit == moved.suit and kept.rank == moved.rank + 1


def _joined_run(state: SpiderState, src: int, dst: int, k: int) -> int:
    """Length of the destination run when this move is a same-suit join.

    Returns 0 when the moved card does not continue the destination suit.
    """

    dest = state.columns[dst].face_up
    if not dest:
        return 0
    face = state.columns[src].face_up
    head = face[-k]
    top = dest[-1]
    if top.suit != head.suit or top.rank != head.rank + 1:
        return 0
    length = _top_run(dest) + 1
    index = len(face) - k
    while index + 1 < len(face):
        upper = face[index]
        lower = face[index + 1]
        if upper.suit != lower.suit or upper.rank != lower.rank + 1:
            break
        length += 1
        index += 1
    return length


def _longest_gap(state: SpiderState) -> int:
    """Cards covering the nearest card that would lengthen the longest run.

    Runs shorter than 8 do not steer the band. Zero means that card is already
    the top of its column. A missing card that is not on the tableau sorts
    behind one that is.
    """

    longest = _max_run(state)
    if longest < 8:
        return 0
    best: Optional[int] = None
    for column in state.columns:
        face = column.face_up
        if _top_run(face) != longest or not face:
            continue
        top = face[-1]
        bottom = top.rank + longest - 1
        wanted = []
        if top.rank > 1:
            wanted.append(top.rank - 1)
        if bottom < 13:
            wanted.append(bottom + 1)
        for rank in wanted:
            for other in state.columns:
                above = _cards_above(other, top.suit, rank)
                if above is None:
                    continue
                if best is None or above < best:
                    best = above
    if best is None:
        return 8
    return best


def _band_key(state: SpiderState, g: int, sequence: int) -> Tuple[int, ...]:
    """Lower is better. A longer run outranks a removed suit.

    Once a run reaches 8, freeing the card that lengthens it outranks an
    extra bond. A completion is still the only move when it is legal, so
    taking the suit does not have to outrank the run it replaces.
    """

    return (
        -_max_run(state),
        _longest_gap(state),
        -len(state.foundations),
        face_down_count(state),
        -_bonds(state),
        int(g),
        int(sequence),
    )


def _dig_key(state: SpiderState, g: int, sequence: int) -> Tuple[int, ...]:
    """Lower is better. A removed suit stays in the band beside the long run."""

    return (
        -len(state.foundations),
        _longest_gap(state),
        face_down_count(state),
        -_bonds(state),
        -len(state.stock),
        int(g),
        int(sequence),
    )


def _needed_on_tableau(state: SpiderState) -> bool:
    """True when a card that would lengthen a run is already on the tableau."""

    for suit, rank in _missing_cards(state):
        for column in state.columns:
            if _cards_above(column, suit, rank) is not None:
                return True
    return False


def _deal_connects(state: SpiderState) -> bool:
    """True when the next row is worth dealing.

    A same-suit landing is enough, and so is a card a built run is waiting
    for. A mixed landing waits while that card is still on the tableau.
    """

    if len(state.stock) < 10:
        return False
    same = False
    mixed = False
    for index, card in enumerate(state.stock[-10:]):
        top = state.columns[index].top()
        if top is None or top.rank != card.rank + 1:
            continue
        if top.suit == card.suit:
            same = True
        else:
            mixed = True
    missing = set(_missing_cards(state))
    brings_needed = any((card.suit, card.rank) in missing for card in state.stock[-10:])
    if same or brings_needed:
        return True
    if not mixed or _needed_on_tableau(state):
        return False
    return True


def _race_options(state: SpiderState, depth: int) -> List[Action]:
    """Suit builds and turns, otherwise one connecting deal, otherwise a rearrangement.

    A row that lands on nothing is not dealt while a tableau move remains.
    A second deal waits until a tableau move has been played.
    """

    builds = [action for action in _progress_options(state, depth) if action != ("deal",)]
    if builds:
        return builds
    if state.last_move != ("deal",) and _deal_connects(state):
        return [("deal",)]
    return [
        action
        for action in all_legal_actions(state)
        if not is_deal(action) and not _pure_undo(state, action)
    ]


def _lookahead_key(state: SpiderState, action: Action) -> Tuple[int, int, int]:
    """Prefer moving a card off a buried card, without breaking a run."""

    if len(action) != 3:
        return (2, 1, 0)
    src, _dst, k = action
    buried = 0 if state.columns[src].face_down else 1
    split = 1 if _splits_run(state, src, k) else 0
    return (buried, split, int(src))


def _head_splits_longest(state: SpiderState, head: Action) -> bool:
    if len(head) != 3:
        return False
    src, _dst, k = head
    longest = _max_run(state)
    if longest <= 1 or _top_run(state.columns[src].face_up) < longest:
        return False
    return _splits_run(state, src, k)


def _suit_progress(state: SpiderState, action: Action) -> bool:
    """True when this move finishes a suit or turns the card that can."""

    if len(action) != 3:
        return False
    src, dst, k = action
    if _would_complete(state, src, dst, k):
        return True
    if not _turns(state, action) or not state.columns[src].face_down:
        return False
    buried = state.columns[src].face_down[-1]
    return (buried.suit, buried.rank) in set(_missing_cards(state))


def _missing_cards(state: SpiderState) -> List[Tuple[str, int]]:
    """The one card that would make the longest same-suit run longer.

    A run is lengthened by placing the next lower card on its exposed end,
    or by moving the run onto the next higher card. An ace has no lower
    card. A king is already the high end.
    """

    missing: List[Tuple[str, int]] = []
    seen = set()
    for column in state.columns:
        face = column.face_up
        length = _top_run(face)
        if length < 4:
            continue
        top = face[-1]
        bottom = top.rank + length - 1
        ranks = []
        if top.rank > 1:
            ranks.append(top.rank - 1)
        if bottom < 13:
            ranks.append(bottom + 1)
        for rank in ranks:
            key = (top.suit, rank)
            if key in seen:
                continue
            seen.add(key)
            missing.append(key)
    return missing


def _cards_above(column, suit: str, rank: int) -> Optional[int]:
    """Cards covering this rank. Zero means it is already the top card."""

    face = column.face_up
    for offset, card in enumerate(reversed(face)):
        if card.suit == suit and card.rank == rank:
            return offset
    for offset, card in enumerate(reversed(column.face_down)):
        if card.suit == suit and card.rank == rank:
            return len(face) + offset
    return None


def _cover_depth(face_up) -> int:
    """Cards sitting on a longer same-suit run, when those cards do not extend it."""

    top_len = _top_run(face_up)
    if top_len <= 0 or top_len >= len(face_up):
        return 0
    buried = _top_run(face_up[:-top_len])
    if buried < 4 or top_len >= buried:
        return 0
    return top_len


def _protected_columns(state: SpiderState) -> set:
    return {
        index
        for index, column in enumerate(state.columns)
        if _top_run(column.face_up) >= 4
    }


def _peel_continues(state: SpiderState, src: int, action: Action, above: int) -> bool:
    """True when this peel exposes the target, turns the column, or can be followed."""

    face_len = len(state.columns[src].face_up)
    _src, _dst, k = action
    if above < face_len and k == above:
        return True
    if above >= face_len and k == face_len:
        return True
    child = state.clone()
    apply_action(child, action)
    for nxt in all_legal_actions(child):
        if len(nxt) != 3 or nxt[0] != src or _pure_undo(child, nxt):
            continue
        if _splits_run(child, src, nxt[2]) and _top_run(child.columns[src].face_up) >= 4:
            continue
        return True
    return False


def _clear_buried(state: SpiderState, src: int, above: int) -> Optional[Action]:
    """Move cards off ``src`` only when that actually approaches the buried card.

    A shorter stack that leaves a card with nowhere to go is not a peel.
    Splitting a run of four or more is not a peel either.
    """

    face_len = len(state.columns[src].face_up)
    limit = face_len if above >= face_len else above
    if limit <= 0:
        return None
    protect = _protected_columns(state)
    chosen: Optional[Action] = None
    for action in all_legal_actions(state):
        if len(action) != 3 or action[0] != src:
            continue
        _src, dst, k = action
        if k > limit or dst in protect or _head_splits_longest(state, action):
            continue
        if _splits_run(state, src, k) and _top_run(state.columns[src].face_up) >= 4:
            continue
        if not _peel_continues(state, src, action, above):
            continue
        if chosen is None or k > chosen[2]:
            chosen = action
    return chosen


def _peel_covered_runs(state: SpiderState) -> List[Action]:
    """Lift a foreign pile off a longer same-suit run."""

    protect = _protected_columns(state)
    peels: List[Action] = []
    for src, column in enumerate(state.columns):
        cover = _cover_depth(column.face_up)
        if cover <= 0:
            continue
        chosen: Optional[Action] = None
        for action in all_legal_actions(state):
            if len(action) != 3 or action[0] != src or _pure_undo(state, action):
                continue
            _src, dst, k = action
            if k > cover or dst in protect or _head_splits_longest(state, action):
                continue
            if chosen is None or k > chosen[2]:
                chosen = action
        if chosen is not None:
            peels.append(chosen)
    return peels


def _uncover_needed(state: SpiderState) -> List[Action]:
    """First move toward the buried card a built run is waiting for.

    The shallowest buried card wins. A longer run wins a tie, so a suit
    that is nearly finished is not passed over for an equally close card.
    """

    runs: List[Tuple[int, str]] = []
    for column in state.columns:
        face = column.face_up
        length = _top_run(face)
        if length >= 4 and face:
            runs.append((length, face[-1].suit))
    best: Optional[Tuple[int, int, Action]] = None
    for suit, rank in _missing_cards(state):
        run_len = max((length for length, run_suit in runs if run_suit == suit), default=0)
        for src, column in enumerate(state.columns):
            above = _cards_above(column, suit, rank)
            if above is None or above <= 0:
                continue
            move = _clear_buried(state, src, above)
            if move is None:
                continue
            rank_key = (above, -run_len)
            if best is not None and rank_key >= (best[0], best[1]):
                continue
            best = (above, -run_len, move)
    if best is None:
        return []
    return [best[2]]


def _sequence_heads(state: SpiderState, depth: int) -> List[Action]:
    """First moves of tableau sequences that turn a card or finish a suit.

    ``depth`` counts the moves in the sequence, including the turn. A
    depth of 1 is the turn itself and is handled by the caller. The
    first move that finishes a suit, or turns the card the longest run
    is waiting for, is returned immediately. Other uncovering moves are
    used only when that card is not within reach. The sequence does not
    start by breaking the longest run.
    """

    if depth <= 1:
        return []
    ordinary: List[Action] = []
    splits: List[Action] = []
    priority_splits: List[Action] = []
    seen = set()
    queue: Deque[Tuple[SpiderState, int, Optional[Action]]] = deque()
    queue.append((state.clone(), 0, None))
    steps = 0
    while queue and steps < 400:
        current, distance, head = queue.popleft()
        if distance >= depth:
            continue
        steps += 1
        actions = [
            action
            for action in all_legal_actions(current)
            if not is_deal(action) and not _pure_undo(current, action)
        ]
        actions.sort(key=lambda action: _lookahead_key(current, action))
        for action in actions:
            if _direct(current, action):
                if head is None:
                    continue
                if _suit_progress(current, action):
                    if not _head_splits_longest(state, head):
                        return [head]
                    if head not in priority_splits:
                        priority_splits.append(head)
                    continue
                bucket = splits if _head_splits_longest(state, head) else ordinary
                if len(bucket) < 6 and head not in bucket:
                    bucket.append(head)
                continue
            if distance + 1 >= depth:
                continue
            if distance == 0 and _head_splits_longest(state, action):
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
    if priority_splits:
        return priority_splits[:1]
    return ordinary or splits


def _shallowest_rank(column, rank: int) -> Optional[int]:
    """Cards covering the nearest card of this rank. Zero means it is the top."""

    face = column.face_up
    for offset, card in enumerate(reversed(face)):
        if card.rank == rank:
            return offset
    for offset, card in enumerate(reversed(column.face_down)):
        if card.rank == rank:
            return len(face) + offset
    return None


def _inside_its_run(column, above: int) -> bool:
    """True when the card above this one continues the same suit."""

    face = column.face_up
    if above <= 0 or above >= len(face):
        return False
    index = len(face) - 1 - above
    card = face[index]
    cover = face[index + 1]
    return cover.suit == card.suit and cover.rank + 1 == card.rank


def _expose_exactly(
    state: SpiderState,
    src: int,
    above: int,
    banned_dst: set,
) -> Optional[Action]:
    """Move exactly the cards that cover one buried card."""

    face = state.columns[src].face_up
    face_len = len(face)
    if above <= 0:
        return None
    limit = face_len if above >= face_len else above
    protect = _protected_columns(state)
    chosen: Optional[Action] = None
    chosen_join = -1
    for action in all_legal_actions(state):
        if len(action) != 3 or action[0] != src or _pure_undo(state, action):
            continue
        _src, dst, k = action
        if k != limit or dst in banned_dst or dst in protect:
            continue
        if _head_splits_longest(state, action):
            continue
        if _splits_run(state, src, k) and _top_run(face) >= 4:
            continue
        joined = _joined_run(state, src, dst, k)
        if chosen is None or joined > chosen_join:
            chosen = action
            chosen_join = joined
    return chosen


def _approach_home(state: SpiderState, rank: int, banned: set, depth: int) -> List[Action]:
    """First move that uncovers a card of ``rank`` without splitting a built run.

    An exposed card of that rank needs nothing. A card sitting inside its
    own run is left there. Otherwise the cards covering the shallowest
    copy are moved. When those cards cannot move, the card covering their
    home is moved first.
    """

    if depth <= 0 or rank < 1 or rank > 13:
        return []
    homes: List[Tuple[int, int]] = []
    exposed = False
    for index, column in enumerate(state.columns):
        if index in banned:
            continue
        above = _shallowest_rank(column, rank)
        if above is None or _inside_its_run(column, above):
            continue
        if above == 0:
            exposed = True
            continue
        homes.append((above, index))
    if exposed:
        return []
    homes.sort()
    for above, index in homes:
        move = _expose_exactly(state, index, above, banned)
        if move is not None:
            return [move]
        face = state.columns[index].face_up
        if not face or face[-1].rank >= 13:
            continue
        nested = _approach_home(state, face[-1].rank + 1, banned | {index}, depth - 1)
        if nested:
            return nested
    return []


def _rescue_buried_run(state: SpiderState) -> List[Action]:
    """Lift the card on the longest buried run before a shorter pile takes its home.

    Runs shorter than 8 stay with the ordinary peel. A king has no higher
    card, so it is left to that peel as well.
    """

    target: Optional[Tuple[int, int]] = None
    for src, column in enumerate(state.columns):
        face = column.face_up
        cover = _cover_depth(face)
        if cover <= 0 or not face:
            continue
        buried = _top_run(face[:-cover])
        if buried < 8:
            continue
        if target is None or buried > target[0]:
            target = (buried, src)
    if target is None:
        return []
    cover_card = state.columns[target[1]].face_up[-1]
    if cover_card.rank >= 13:
        return []
    return _approach_home(state, cover_card.rank + 1, {target[1]}, 4)


def _progress_options(state: SpiderState, depth: int) -> List[Action]:
    """Moves that build a suit, turn a card, or set one of those up.

    A finished suit is taken immediately. A card covering a run of eight
    or more is freed before any shorter pile takes the spot that would
    receive it. A join that makes the longest same-suit run longer is
    kept together with any turn, so the band can follow the run instead
    of peeling the board bare. A join that does not lengthen that run is
    played only when the card that run needs is not buried. A deal is
    last, and only when the row it places makes a turn or a completion legal.
    """

    legal = [action for action in all_legal_actions(state) if not _pure_undo(state, action)]
    completing = [
        action
        for action in legal
        if not is_deal(action) and len(action) == 3 and _would_complete(state, *action)
    ]
    if completing:
        return completing
    rescue = _rescue_buried_run(state)
    if rescue:
        return rescue
    peels = _peel_covered_runs(state)

    longest = _max_run(state)
    extending: List[Action] = []
    building: List[Action] = []
    turns: List[Action] = []
    joins: List[Action] = []
    for action in legal:
        if is_deal(action) or len(action) != 3:
            continue
        src, dst, k = action
        if _turns(state, action):
            turns.append(action)
        if _splits_run(state, src, k):
            continue
        built = _joined_run(state, src, dst, k)
        if built <= 0:
            continue
        joins.append(action)
        if built >= 3:
            building.append(action)
        if built > longest:
            extending.append(action)

    enabled: List[Action] = []
    if not turns:
        for action in legal:
            if is_deal(action) or action in extending:
                continue
            snap = capture_state(state, action)
            apply_action(state, action)
            useful = _has_direct(state)
            restore_state(state, snap)
            if useful:
                enabled.append(action)

    if peels or extending or building or turns or enabled:
        chosen: List[Action] = []
        seen_actions = set()
        for action in peels + extending + building + turns + enabled:
            if action in seen_actions:
                continue
            seen_actions.add(action)
            chosen.append(action)
        return chosen
    uncovered = _uncover_needed(state)
    if uncovered:
        return uncovered
    if joins:
        return joins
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
    """Follow suit-building lines until one line finishes or the budget ends.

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
    band: List[Tuple] = [_band_key(root, 0, 0) + (0, root, tuple())]
    seen[pack_whole_game_identity(root)] = 0
    sequence = 1
    best_score = (len(root.foundations), _max_run(root), -face_down_count(root))
    quiet_rounds = 0
    reserve: List[Tuple] = []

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
                longest_run=_max_run(state),
                bonds=_bonds(state),
                stock=len(state.stock),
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
        round_score = best_score
        for item in band:
            g = item[7]
            state = item[8]
            actions = item[9]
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
            for action in _race_options(state, depth):
                step = step_cost(state, action)
                child_g = int(g) + int(step)
                if ceiling is not None and child_g > ceiling:
                    continue
                child = state.clone()
                apply_action(child, action)
                path = actions + (action,)
                child_len = len(path)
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
                if previous is not None and previous <= child_len:
                    continue
                seen[key] = child_len
                score = (len(child.foundations), _max_run(child), -face_down_count(child))
                if score > round_score:
                    round_score = score
                nxt.append(_band_key(child, child_len, sequence) + (child_g, child, path))
                sequence += 1
        if nodes >= limit:
            break
        if not nxt:
            if reserve:
                probe_index = 0
                reserve.sort(key=lambda item: item[:7])
                band = reserve[:width]
                del reserve[:width]
                continue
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
        half = max(1, width // 2)
        builders = sorted(nxt, key=lambda item: item[:7])[:half]
        diggers = sorted(
            nxt,
            key=lambda item: _dig_key(item[8], item[5], item[6]),
        )[:half]
        band = []
        kept = set()
        for item in builders + diggers:
            if item[6] in kept:
                continue
            kept.add(item[6])
            band.append(item)
        reserve.extend(item for item in nxt if item[6] not in kept)
        if len(reserve) > 2000:
            reserve.sort(key=lambda item: item[:7])
            del reserve[2000:]
        if round_score > best_score:
            best_score = round_score
            quiet_rounds = 0
        else:
            quiet_rounds += 1
            if quiet_rounds >= 6:
                width = min(160, width * 2)
                quiet_rounds = 0
        top = band[0]
        note(top[8], top[7], len(top[9]))

    return _result(
        stop_reason="fallback",
        nodes=nodes,
        solved=False,
        solution_g=None,
        actions=[],
        replayed_cost=replayed_cost,
        cost_ceiling=ceiling,
    )
