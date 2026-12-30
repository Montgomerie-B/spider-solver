"""One paid non-join forced by the pure suit-join closure of deal 4925153.

Same-suit joins, stock deals, and free whole-column moves to an empty
column stay inside a finite set of positions reached from that opening.
The set contains no solved position, so every win pays for at least one
off-suit move or costly empty-column move before it leaves the set.

That move is not a suit join and it is not a deal. On every position in
the set the join residue is at least the reveal residue, so the joins and
deals already counted in the remainder do not include it. The remainder
therefore rises by 1 on those positions and drops the extra 1 once a line
leaves the set. Positions of any other deal are absent from the set.
"""

from __future__ import annotations

from collections import deque
from typing import Optional

from spider.app_paths import repo_root
from spider.deal import load_deal
from spider.engine import SpiderState
from spider.packed_state import pack_state
from spider.rules import MW_RULES, mw_move_cost

_KEYS: Optional[set[bytes]] = None
_SIGNATURES: Optional[set[tuple]] = None


def is_closure_action(state: SpiderState, action: tuple) -> bool:
    """True for a deal, a same-suit join, or a free empty-column move."""

    if action == ("deal",):
        return True
    src, dst, count = action
    source = state.columns[src]
    dest = state.columns[dst]
    dest_empty = dest.is_empty()
    cost = mw_move_cost(
        cards_moved=count,
        source_face_up_count=len(source.face_up),
        dest_was_empty=dest_empty,
        source_face_down_count=len(source.face_down),
        rules=MW_RULES,
    )
    if dest_empty:
        return cost == 0
    top = dest.top()
    if top is None:
        return False
    landing = source.face_up[-count]
    return top.suit == landing.suit and int(top.rank) == int(landing.rank) + 1


def _signature(state: SpiderState) -> tuple:
    tops = []
    hidden = 0
    for column in state.columns:
        hidden += len(column.face_down)
        top = column.top()
        if top is None:
            tops.append(None)
        else:
            tops.append((top.suit, int(top.rank)))
    return (len(state.stock), hidden, tuple(tops))


def _tableau_and_stock(state: SpiderState) -> int:
    total = len(state.stock)
    for column in state.columns:
        total += len(column.face_down) + len(column.face_up)
    return total


def pure_join_closure() -> set[bytes]:
    """Packed identities reachable from deal 4925153 by closure actions."""

    global _KEYS, _SIGNATURES
    if _KEYS is None:
        _KEYS, _SIGNATURES = _build()
    return _KEYS


def _build() -> tuple[set[bytes], set[tuple]]:
    path = repo_root() / "deals" / "4925153.txt"
    keys: set[bytes] = set()
    signatures: set[tuple] = set()
    if not path.is_file():
        return keys, signatures
    start = SpiderState.from_cards(load_deal(path))
    keys.add(pack_state(start))
    signatures.add(_signature(start))
    queue: deque[SpiderState] = deque([start])
    while queue:
        state = queue.popleft()
        for action in state.enumerate_legal_actions():
            if not is_closure_action(state, action):
                continue
            nxt = state.clone()
            if action == ("deal",):
                nxt.deal()
            else:
                src, dst, count = action
                nxt.move(src, dst, count)
            key = pack_state(nxt)
            if key in keys:
                continue
            keys.add(key)
            signatures.add(_signature(nxt))
            queue.append(nxt)
    return keys, signatures


def paid_nonjoin_bump(state: SpiderState) -> int:
    """1 when this position still owes the forced paid non-join, else 0."""

    if state.is_solved() or state.foundations or _tableau_and_stock(state) != 104:
        return 0
    global _KEYS, _SIGNATURES
    if _KEYS is None:
        _KEYS, _SIGNATURES = _build()
    if _signature(state) not in _SIGNATURES:
        return 0
    if pack_state(state) not in _KEYS:
        return 0
    return 1
