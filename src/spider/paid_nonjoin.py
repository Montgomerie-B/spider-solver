"""Two paid non-joins forced on deal 4925153.

Same-suit joins, stock deals, and free whole-column moves to an empty
column stay inside a finite set of positions reached from that opening.
One paid non-join, followed by those same moves, stays inside a second
finite set. Neither set contains a solved position or a foundation, so
every win pays for two off-suit moves or costly empty-column moves before
it can remove a suit.

Those moves are not suit joins and they are not deals. On the pure closure
the join residue is at least the reveal residue, so the joins and deals
already counted in the remainder do not include them. The remainder rises
by 2 there. After one such move it rises by 1. After the second it drops
the extra charge. Positions of any other deal are absent from both sets.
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
_ONE: Optional[set[bytes]] = None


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


def one_nonjoin_region() -> set[bytes]:
    """Packed positions reached by one paid non-join and then closure moves.

    The pure closure is not included. An empty set means the packed file is
    absent, and the closure then keeps the single-move charge.
    """

    global _ONE
    if _ONE is None:
        _ONE = _load_one_nonjoin()
    return _ONE


def _load_one_nonjoin() -> set[bytes]:
    path = repo_root() / "deals" / "4925153_one_nonjoin.packs"
    keys: set[bytes] = set()
    if not path.is_file():
        return keys
    blob = path.read_bytes()
    if len(blob) < 10 or blob[:4] != b"NJ01":
        return keys
    count = int.from_bytes(blob[4:8], "big")
    width = int.from_bytes(blob[8:10], "big")
    body = blob[10:]
    if width <= 0 or len(body) != count * width:
        return keys
    for index in range(count):
        start = index * width
        keys.add(body[start : start + width])
    return keys


def paid_nonjoin_bump(state: SpiderState) -> int:
    """2, 1, or 0 paid non-joins still forced before a foundation."""

    if state.is_solved() or state.foundations or _tableau_and_stock(state) != 104:
        return 0
    global _KEYS, _SIGNATURES
    if _KEYS is None:
        _KEYS, _SIGNATURES = _build()
    key = pack_state(state)
    if _signature(state) in _SIGNATURES and key in _KEYS:
        return 2 if one_nonjoin_region() else 1
    if key in one_nonjoin_region():
        return 1
    return 0
