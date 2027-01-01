"""Generic research action helpers.

No experiment imports. Corrected MobilityWare costing is ``rules.mw_move_cost``
via ``step_cost`` / ``apply_action``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Union

from spider.cards import Card, rank_str
from spider.deal import load_deal
from spider.engine import SpiderState
from spider.metrics import Action
from spider.rules import MW_RULES, MobilityWareRules, deal_cost, mw_move_cost

SolverAction = Union[Action, str]


def is_deal(action: SolverAction) -> bool:
    return action == ("deal",) or action == "deal"


def stock_rows(state: SpiderState) -> int:
    return len(state.stock) // 10


def stock_deal_rows(stock: Sequence[Card]) -> List[List[Card]]:
    """Engine Deal order: each Deal consumes ``stock[-10:]`` left-to-right."""

    remaining = list(stock)
    rows: List[List[Card]] = []
    while len(remaining) >= 10:
        rows.append(list(remaining[-10:]))
        remaining = remaining[:-10]
    return rows


def face_down_count(state: SpiderState) -> int:
    return sum(len(col.face_down) for col in state.columns)


def empty_column_indices(state: SpiderState) -> Tuple[int, ...]:
    return tuple(index for index, col in enumerate(state.columns) if col.is_empty())


def pretty_card(card) -> str:
    return f"{rank_str(card.rank)}{card.suit.upper()}"


def as_actions(raw) -> List[Action]:
    out: List[Action] = []
    for item in raw:
        if item == "deal" or item == ["deal"] or item == ("deal",):
            out.append(("deal",))
        else:
            out.append((int(item[0]), int(item[1]), int(item[2])))
    return out


def dump_actions(actions: Sequence[Action]):
    return [list(a) if a != ("deal",) else ["deal"] for a in actions]


def format_moves_text(actions: Sequence[Action], *, header: str = "") -> str:
    lines = []
    if header:
        lines.append(header.rstrip())
        if not header.endswith("\n"):
            lines.append("")
    for action in actions:
        if action == ("deal",):
            lines.append("deal")
        else:
            src, dst, k = action  # type: ignore[misc]
            lines.append(f"move {src + 1} {dst + 1} {k}")
    lines.append("")
    return "\n".join(lines)


def opening_from_deal(path: Path) -> SpiderState:
    return SpiderState.from_cards(list(load_deal(path)))


def step_cost(
    state: SpiderState,
    action: SolverAction,
    *,
    rules: MobilityWareRules = MW_RULES,
) -> int:
    if is_deal(action):
        return deal_cost()
    src, dst, k = action  # type: ignore[misc]
    src_col = state.columns[src]
    dst_col = state.columns[dst]
    return mw_move_cost(
        cards_moved=k,
        source_face_up_count=len(src_col.face_up),
        dest_was_empty=dst_col.is_empty(),
        source_face_down_count=len(src_col.face_down),
        rules=rules,
    )


def apply_action(
    state: SpiderState,
    action: SolverAction,
    *,
    rules: MobilityWareRules = MW_RULES,
) -> int:
    if is_deal(action):
        return state.deal(rules=rules)
    src, dst, k = action  # type: ignore[misc]
    return state.move(src, dst, k, rules=rules)


def capture_state(state: SpiderState, action: SolverAction) -> tuple:
    if is_deal(action):
        cols = tuple((col.face_down[:], col.face_up[:]) for col in state.columns)
        return ("d", cols, state.stock[:], state.foundations[:], state.last_move)
    src, dst, _k = action  # type: ignore[misc]
    sc = state.columns[src]
    dc = state.columns[dst]
    return (
        "m",
        src,
        dst,
        sc.face_down[:],
        sc.face_up[:],
        dc.face_down[:],
        dc.face_up[:],
        state.foundations[:],
        state.last_move,
    )


def restore_state(state: SpiderState, snap: tuple) -> None:
    if snap[0] == "d":
        _kind, cols, stock, found, last = snap
        for col, (face_down, face_up) in zip(state.columns, cols):
            col.face_down[:] = face_down
            col.face_up[:] = face_up
        state.stock[:] = stock
        state.foundations[:] = found
        state.last_move = last
        return
    _kind, src, dst, sfd, sfu, dfd, dfu, found, last = snap
    sc = state.columns[src]
    dc = state.columns[dst]
    sc.face_down[:] = sfd
    sc.face_up[:] = sfu
    dc.face_down[:] = dfd
    dc.face_up[:] = dfu
    state.foundations[:] = found
    state.last_move = last


def tableau_actions(state: SpiderState, *, rules: MobilityWareRules = MW_RULES) -> List[Action]:
    """Engine-legal tableau primitives. Deal is omitted."""

    return [action for action in state.enumerate_legal_actions(rules=rules) if action != ("deal",)]


def all_legal_actions(state: SpiderState, *, rules: MobilityWareRules = MW_RULES) -> List[Action]:
    """Engine-legal primitives including Deal when the engine says Deal is legal.

    Does not invent Deal legality. Unrestricted Deal is whatever ``rules``
    and ``SpiderState.enumerate_legal_actions`` already allow.
    """

    return list(state.enumerate_legal_actions(rules=rules))


def engine_tableau_actions(
    state: SpiderState, *, rules: MobilityWareRules = MW_RULES
) -> Tuple[List[Action], List[dict]]:
    """Compatible (actions, surprises) pair. Surprises unused; all tableau moves kept."""

    return tableau_actions(state, rules=rules), []


def rss_mb() -> Optional[float]:
    """Peak RSS of this process, plus child processes when the host reports them.

    Windows keeps the historical working-set query. Other hosts use
    ``ru_maxrss`` for this process and its children. Search order is unchanged.
    """

    measured = _windows_memory_mb()
    if measured is not None:
        return measured[0]
    return _posix_aggregate_rss_mb()


def working_set_mb() -> Optional[float]:
    """Current Windows working set. Peak stays on ``rss_mb``."""

    measured = _windows_memory_mb()
    if measured is None:
        return None
    return measured[1]


def release_unused_working_set() -> None:
    """Ask Windows to drop pages this process has already freed.

    ``rss_mb`` stays the peak. After a frontier spills, the abort follows
    ``working_set_mb``, and freed heap pages otherwise stay charged.
    """

    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.GetCurrentProcess()
        kernel32.SetProcessWorkingSetSize(
            handle,
            ctypes.c_size_t(-1),
            ctypes.c_size_t(-1),
        )
    except (OSError, AttributeError):
        return


def _windows_memory_mb() -> Optional[tuple]:
    """Peak and current working set, in megabytes, or None off Windows."""
    try:
        import ctypes
        from ctypes import wintypes

        class _PMC(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _PMC()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_PMC),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        handle = kernel32.GetCurrentProcess()
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return None
        scale = 1024.0 * 1024.0
        return (
            counters.PeakWorkingSetSize / scale,
            counters.WorkingSetSize / scale,
        )
    except Exception:
        return None


def _posix_aggregate_rss_mb() -> Optional[float]:
    try:
        import resource

        total = 0
        seen = False
        for who in (resource.RUSAGE_SELF, getattr(resource, "RUSAGE_CHILDREN", None)):
            if who is None:
                continue
            total += int(resource.getrusage(who).ru_maxrss)
            seen = True
        if not seen:
            return None
        if sys.platform == "darwin":
            return total / (1024.0 * 1024.0)
        return total / 1024.0
    except Exception:
        return None


def foundation_suits(state: SpiderState) -> List[str]:
    return [run[0].suit for run in state.foundations if run]
