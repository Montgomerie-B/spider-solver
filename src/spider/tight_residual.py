"""One or two moves the previous bound left on a finite tight set.

From the opening of deal 4925153, the edges on which the admissible
remainder was exactly tight reach 1184 positions. Every edge that leaves
that set still had at least one point of slack, and none of the tight
edges was free. Raising the set by one keeps the bound admissible.
Repeating the closure under that raised bound reaches 5052 positions on
the same terms. The opening is in the inner set, so its remainder rises
by 2. Positions outside both sets, including prefix 57 of the replayed
135, are unchanged.

This is not a third forced non-join, and it does not raise the proved
floor of N minus D.
"""

from __future__ import annotations

from typing import Optional

from spider.app_paths import repo_root
from spider.engine import SpiderState
from spider.packed_state import pack_state

_TABLE: Optional[dict[bytes, int]] = None


def tight_residual(state: SpiderState) -> int:
    """Extra admissible cost on the proved tight set: 2, 1, or 0."""

    if state.is_solved() or state.foundations or _tableau_and_stock(state) != 104:
        return 0
    return _load().get(pack_state(state), 0)


def tight_residual_table() -> dict[bytes, int]:
    """Packed positions and the extra cost proved for each."""

    return _load()


def _tableau_and_stock(state: SpiderState) -> int:
    total = len(state.stock)
    for column in state.columns:
        total += len(column.face_down) + len(column.face_up)
    return total


def _load() -> dict[bytes, int]:
    global _TABLE
    if _TABLE is None:
        _TABLE = _read()
    return _TABLE


def _read() -> dict[bytes, int]:
    path = repo_root() / "deals" / "4925153_tight_residual.packs"
    table: dict[bytes, int] = {}
    if not path.is_file():
        return table
    blob = path.read_bytes()
    if len(blob) < 10 or blob[:4] != b"TR01":
        return table
    count = int.from_bytes(blob[4:8], "big")
    width = int.from_bytes(blob[8:10], "big")
    body = blob[10:]
    stride = width + 1
    if width <= 0 or len(body) != count * stride:
        return table
    for index in range(count):
        start = index * stride
        extra = body[start]
        if extra not in (1, 2):
            return {}
        table[bytes(body[start + 1 : start + 1 + width])] = extra
    if len(table) != count:
        return {}
    return table
