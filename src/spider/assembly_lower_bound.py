"""Admissible stock-empty assembly cost-to-go.

Current-state facts only. No route history, no canonical, no suit
preference. ``assembly_lb`` is active only when the stock is empty.
``known_stock_remaining`` may also run while cards remain to be dealt,
and only when the tableau, stock, and foundations are one full deal.

Physical remaining suit material is represented as disjoint rank
intervals (visible same-suit descending components, including
singletons, plus face-down singleton cards). For each unfinished
suit we compute the minimum number of those intervals needed to
multicover demand ``m`` copies of ranks 1..13, then convert units
to a paid-move lower bound.

Admissibility argument
----------------------
Stock-empty engine facts (see move-effect tests):

* a legal tableau action moves one same-suit movable block;
* it can merge that block with at most one same-suit destination;
* ``check_seq(dst)`` removes at most one foundation;
* Deal is unavailable, so a foundation cannot be removed for free.

For a suit with ``m`` remaining foundations and ``u`` physical
interval units minimally required to supply the needed rank
multiplicity:

* at least ``m`` tableau actions are required (one foundation
  trigger per action);
* assembling ``u`` units into ``m`` sequences requires at least
  ``u - m`` same-suit joins, and each action supplies at most one
  join.

The last join may also trigger the foundation, so the two counts
must not be added. Therefore::

    suit_lb = max(m, u - m)

One action belongs to one suit (one block, one destination, at most
one foundation), so::

    assembly_lb = sum(suit_lb)

The bound ignores blockers, parking, off-suit receivers, and
geometry. That is intentional: it is a lower bound. If covering is
infeasible or any subcase is undefined, the suit contributes only
``m`` (still admissible) and never a fabricated high number.

Interval multicover
-------------------
Ranks are a line. Given intervals, the leftmost-residual /
farthest-reaching greedy is optimal for interval multicover
(standard exchange: any interval chosen to cover the leftmost
unsatisfied rank may be replaced by a farthest-reaching alternative
without losing coverage to the right; points left of the residual
are already satisfied). Tests cross-check greedy against brute-force
subset search on many small instances.
"""

from __future__ import annotations

from collections import Counter
from typing import List, Optional, Sequence, Tuple

from spider.engine import SpiderState
from spider.paid_nonjoin import paid_nonjoin_bump
from spider.tight_residual import tight_residual
from spider.research_actions import foundation_suits, stock_rows
from spider.structural_analysis import SUITS

Interval = Tuple[int, int]
RANKS = tuple(range(1, 14))


def copies_remaining(state: SpiderState) -> dict:
    founded = Counter(foundation_suits(state))
    return {suit: max(0, 2 - int(founded.get(suit) or 0)) for suit in SUITS}


def physical_units(state: SpiderState, suit: str) -> List[Interval]:
    """Disjoint remaining intervals of ``suit``. Face-down cards are singletons."""

    units: List[Interval] = []
    for col in state.columns:
        for card in col.face_down:
            if card.suit == suit:
                units.append((card.rank, card.rank))
        up = col.face_up
        i = 0
        while i < len(up):
            j = i + 1
            while (
                j < len(up)
                and up[j].suit == up[i].suit
                and up[j - 1].rank == up[j].rank + 1
            ):
                j += 1
            if up[i].suit == suit:
                high = int(up[i].rank)
                low = int(up[j - 1].rank)
                if low > high:
                    low, high = high, low
                units.append((low, high))
            i = j
    return units


def min_interval_multicover(
    intervals: Sequence[Interval],
    demand: Sequence[int],
) -> Optional[int]:
    """Minimum intervals to meet per-rank demand. ``None`` if infeasible.

    ``demand[r]`` is required coverage of rank ``r`` for ``r`` in 1..13.
    Greedy leftmost-residual / farthest-reach. Optimal for intervals.
    """

    need = [0] + [int(demand[r]) if r < len(demand) else 0 for r in RANKS]
    unused = [(int(lo), int(hi), i) for i, (lo, hi) in enumerate(intervals)]
    used = [False] * len(unused)
    chosen = 0
    for p in RANKS:
        while need[p] > 0:
            best_i = -1
            best_hi = -1
            for i, (lo, hi, _orig) in enumerate(unused):
                if used[i] or lo > p or hi < p:
                    continue
                if hi > best_hi:
                    best_hi = hi
                    best_i = i
            if best_i < 0:
                return None
            lo, hi, _orig = unused[best_i]
            used[best_i] = True
            chosen += 1
            for r in range(lo, hi + 1):
                if 1 <= r <= 13 and need[r] > 0:
                    need[r] -= 1
    return chosen


def brute_min_interval_multicover(
    intervals: Sequence[Interval],
    demand: Sequence[int],
) -> Optional[int]:
    """Exact subset enumeration. For tests only (n <= 16)."""

    n = len(intervals)
    if n > 16:
        raise ValueError("brute-force limited to 16 intervals")
    need = [int(demand[r]) if r < len(demand) else 0 for r in range(14)]
    best: Optional[int] = None
    for mask in range(1 << n):
        cov = [0] * 14
        cnt = 0
        m = mask
        i = 0
        while m:
            if m & 1:
                lo, hi = intervals[i]
                cnt += 1
                for r in range(int(lo), int(hi) + 1):
                    if 1 <= r <= 13:
                        cov[r] += 1
            m >>= 1
            i += 1
        if all(cov[r] >= need[r] for r in RANKS):
            if best is None or cnt < best:
                best = cnt
    return best


def suit_lower_bound(m: int, u: Optional[int]) -> Tuple[int, bool]:
    """Return ``(suit_lb, defined)``. Undefined cover falls back to ``m``."""

    m = max(0, int(m))
    if m == 0:
        return 0, True
    if u is None:
        return m, False
    u = int(u)
    return max(m, u - m), True


def assembly_bound_detail(state: SpiderState) -> dict:
    """Full telemetry. Inactive (h=0) while stock remains."""

    rows = stock_rows(state)
    remaining = copies_remaining(state)
    by_suit = {}
    total = 0
    u_total = 0
    defined = True
    if rows != 0:
        for suit in SUITS:
            by_suit[suit] = {
                "m": remaining[suit],
                "u": None,
                "suit_lb": 0,
                "units": [],
                "feasible": None,
                "active": False,
            }
        return {
            "h": 0,
            "active": False,
            "stock_rows": rows,
            "defined": True,
            "u_total": 0,
            "by_suit": by_suit,
            "copies_remaining": remaining,
            "foundations": len(state.foundations),
        }
    for suit in SUITS:
        m = remaining[suit]
        units = physical_units(state, suit) if m else []
        if m <= 0:
            by_suit[suit] = {
                "m": 0,
                "u": 0,
                "suit_lb": 0,
                "units": [],
                "feasible": True,
                "active": False,
            }
            continue
        demand = [0] + [m] * 13
        u = min_interval_multicover(units, demand)
        lb, ok = suit_lower_bound(m, u)
        if not ok:
            defined = False
        total += lb
        if u is not None:
            u_total += u
        by_suit[suit] = {
            "m": m,
            "u": u,
            "suit_lb": lb,
            "units": list(units),
            "n_units": len(units),
            "feasible": u is not None,
            "active": True,
        }
    return {
        "h": int(total),
        "active": True,
        "stock_rows": rows,
        "defined": defined,
        "u_total": u_total,
        "by_suit": by_suit,
        "copies_remaining": remaining,
        "foundations": len(state.foundations),
    }


def assembly_lb(state: SpiderState) -> int:
    """Admissible remaining paid-move lower bound. 0 if stock remains."""

    return int(assembly_bound_detail(state)["h"])


def stock_empty_assembly_h(state: SpiderState, g: int = 0) -> int:
    """Kernel callback. ``g`` unused; identity is cheapest-g without h."""

    if stock_rows(state) != 0:
        return 0
    return assembly_lb(state)


def remainder_is_complete(state: SpiderState) -> bool:
    """True when tableau, stock, and foundations are one full two-deck deal.

    A partial fixture does not have a suit multicover, so the known-stock
    term stays off it.
    """

    found = Counter(foundation_suits(state))
    counts: Counter = Counter()
    for column in state.columns:
        for card in list(column.face_down) + list(column.face_up):
            counts[(card.suit, int(card.rank))] += 1
    for card in state.stock:
        counts[(card.suit, int(card.rank))] += 1
    expected = 0
    for suit in SUITS:
        need = max(0, 2 - int(found.get(suit) or 0))
        expected += need * 13
        for rank in RANKS:
            if counts[(suit, rank)] != need:
                return False
    return sum(counts.values()) == expected


def units_with_known_stock(state: SpiderState, suit: str) -> List[Interval]:
    """Tableau intervals plus each still-to-be-dealt stock card as a singleton."""

    units = physical_units(state, suit)
    deals = stock_rows(state)
    # The next deal is the end of the pile. Only complete rows can be dealt.
    coming = list(state.stock[-10 * deals :]) if deals else []
    for card in coming:
        if card.suit == suit:
            units.append((int(card.rank), int(card.rank)))
    return units


def deal_suit_credit(state: SpiderState) -> int:
    """How many future deal placements can be suit actions.

    A dealt card joins, or completes a foundation, only when it lands
    on the next higher rank of the same suit. The dealt card is the new
    top, so a king can do neither: a completed run has the ace on top.
    Cards in the same row are dealt together, and cards in a later row
    are not on the tableau yet, so neither is a landing pad for this
    row. Cards dealt on an earlier row are. One tableau card may be
    counted for more than one row; that can only over-credit.
    """

    deals = stock_rows(state)
    if deals <= 0:
        return 0
    supply: Counter = Counter()
    for column in state.columns:
        for card in list(column.face_down) + list(column.face_up):
            supply[(card.suit, int(card.rank))] += 1
    body = list(state.stock[-10 * deals :])
    total = 0
    for index in range(deals):
        row = body[len(body) - 10 * (index + 1) : len(body) - 10 * index]
        demand: Counter = Counter()
        for card in row:
            rank = int(card.rank)
            if rank < 13:
                demand[(card.suit, rank + 1)] += 1
        for key, count in demand.items():
            total += min(int(count), int(supply[key]))
        for card in row:
            supply[(card.suit, int(card.rank))] += 1
    return int(total)


def known_stock_assembly_detail(state: SpiderState) -> dict:
    """Join actions still required after crediting deals that can join.

    A corrected-cost join lands on a card, so it is never a free
    whole-column move. One tableau action creates at most one join and
    at most one foundation, and the completing join may be that
    foundation, so each suit still costs ``max(m, u - m)``. A deal
    performs such an action only when ``deal_suit_credit`` allows it.
    Crediting every remaining stock card is the kindest case and is
    kept as ``raw_extra_tableau``. The residue used for pruning is::

        extra = max(0, sum(suit_lb) - deal_suit_credit)

    Incomplete material returns an inactive detail and must not prune.
    """

    remaining = copies_remaining(state)
    deals = stock_rows(state)
    dealt = 10 * deals
    inactive = {
        "active": False,
        "defined": True,
        "join_actions": 0,
        "dealt_stock_cards": dealt,
        "deal_suit_credit": 0,
        "raw_extra_tableau": 0,
        "extra_tableau": 0,
        "by_suit": {},
        "copies_remaining": remaining,
    }
    if not remainder_is_complete(state):
        return inactive
    total = 0
    defined = True
    by_suit = {}
    for suit in SUITS:
        m = remaining[suit]
        units = units_with_known_stock(state, suit) if m else []
        if m <= 0:
            by_suit[suit] = {"m": 0, "u": 0, "suit_lb": 0, "feasible": True}
            continue
        demand = [0] + [m] * 13
        u = min_interval_multicover(units, demand)
        lb, ok = suit_lower_bound(m, u)
        if not ok:
            defined = False
        total += lb
        by_suit[suit] = {"m": m, "u": u, "suit_lb": lb, "feasible": u is not None}
    credit = deal_suit_credit(state)
    return {
        "active": True,
        "defined": defined,
        "join_actions": int(total),
        "dealt_stock_cards": dealt,
        "deal_suit_credit": int(credit),
        "raw_extra_tableau": max(0, int(total) - dealt),
        "extra_tableau": max(0, int(total) - int(credit)),
        "by_suit": by_suit,
        "copies_remaining": remaining,
    }


def known_stock_remaining(state: SpiderState) -> int:
    """Admissible remaining cost, using known stock only on a full deal.

    The same deal can also reveal cards, so the reveal residue and the
    join residue share those deals. They are combined by max, then the
    deals themselves are added. Deal credit counts only placements that
    can land on an available same-suit target. With an empty stock this
    is the existing stock-empty assembly bound. Deal 4925153 adds two
    paid non-joins on the pure suit-join closure and one after a single
    paid non-join. A finite tight set of this deal adds four at its core
    and one less on each of the three closures around that core.
    """

    from spider.planner.lower_bounds import compute_solution_lower_bound

    base = compute_solution_lower_bound(state)
    deals = int(base.remaining_deals)
    reveal_extra = max(0, int(base.h_admissible) - deals)
    if stock_rows(state) == 0:
        raw = deals + max(reveal_extra, assembly_lb(state))
    else:
        detail = known_stock_assembly_detail(state)
        if not detail["active"]:
            raw = int(base.h_admissible)
        else:
            raw = deals + max(reveal_extra, int(detail["extra_tableau"]))
    return raw + paid_nonjoin_bump(state) + tight_residual(state)


def completion_key(state: SpiderState, g: int, *, detail: Optional[dict] = None) -> Optional[tuple]:
    """COMPLETION lane key. Inactive before stock exhaustion.

    Primary term is ``f = g + admissible_lb``. No fitted weights.
    """

    if stock_rows(state) != 0:
        return None
    info = detail if detail is not None else assembly_bound_detail(state)
    h = int(info["h"])
    from spider.research_actions import tableau_actions
    from spider.structural_analysis import current_tableau_summary, interference_debt
    from spider.operational_viability import rank_ready_suits

    s = current_tableau_summary(state)
    ranked = rank_ready_suits(state, summary=s, g=g)
    best = ranked.get("best") or {}
    debt = interference_debt(state)
    legal = len(tableau_actions(state))
    blockers = int(best.get("relevant_blockers") or 0)
    bounds = int(debt.get("boundaries_total") or 0)
    return (
        int(g) + h,
        h,
        -int(s["foundations"]),
        int(info.get("u_total") or 0),
        blockers,
        bounds,
        -legal,
        int(g),
    )
