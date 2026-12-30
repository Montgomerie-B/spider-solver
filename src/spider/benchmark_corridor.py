"""Exact check of one verified route against an external score.

The score is a move count with no replayed line. It is not an incumbent.
A finished search with no win proves that one prefix cannot appear in any
corrected-cost game at or below the score. A time, unique, or memory stop
does not. Prefixes before that one stay open.
"""

from __future__ import annotations

from spider.engine import SpiderState
from spider.human_strategy.evaluation import admissible_remaining
from spider.opening_search import search_from_opening


def replay_prefix(opening: SpiderState, actions, index: int) -> tuple[SpiderState, int]:
    """Return the state and corrected cost after the first ``index`` actions."""

    if index < 0 or index > len(actions):
        raise ValueError(f"prefix {index} is outside 0..{len(actions)}")
    state = opening.clone()
    spent = 0
    for action in list(actions)[:index]:
        if action == ("deal",):
            spent += state.deal()
        else:
            src, dst, count = action
            spent += state.move(src, dst, count)
    return state, spent


def prove_prefix_against_score(
    opening: SpiderState,
    actions,
    index: int,
    score: int,
    *,
    time_limit_s: float,
    max_unique: int,
    rss_abort_mb: float,
) -> dict:
    """Prove whether this prefix can sit inside a game of cost ``score`` or less.

    The search ceiling is the room left under the score. Equality stays
    eligible, so a game of cost exactly ``score`` is a hit. The score is
    not passed as an incumbent.
    """

    state, spent = replay_prefix(opening, actions, index)
    room = int(score) - int(spent)
    remainder = int(admissible_remaining(state))
    report = {
        "index": int(index),
        "prefix_g": int(spent),
        "score": int(score),
        "room": int(room),
        "remainder": remainder,
        "searched": False,
    }
    if state.is_solved():
        hit = int(spent) <= int(score)
        report.update(
            stop_reason="complete",
            solved=hit,
            proof=True,
            misses=not hit,
            solution_g=0 if hit else None,
            total_g=int(spent) if hit else None,
            cost_ceiling=int(room),
            ceiling_kind="solved_prefix",
            unique=1,
            expanded=0,
            lower_bound_prunes=0,
        )
        report["text"] = _text(report)
        return report
    result = search_from_opening(
        state,
        time_limit_s=float(time_limit_s),
        max_unique=int(max_unique),
        rss_abort_mb=float(rss_abort_mb),
        cost_ceiling=int(room),
    )
    solved = bool(result["solved"])
    proof = bool(result["proof"])
    total = None
    if solved and result["solution_g"] is not None:
        total = int(spent) + int(result["solution_g"])
    report.update(
        searched=True,
        stop_reason=result["stop_reason"],
        solved=solved,
        proof=proof,
        misses=proof and not solved,
        solution_g=result["solution_g"],
        total_g=total,
        cost_ceiling=result["cost_ceiling"],
        ceiling_kind=result["ceiling_kind"],
        unique=result["unique"],
        expanded=result["expanded"],
        lower_bound_prunes=result["lower_bound_prunes"],
        replay_ok=result["replay_ok"],
    )
    report["text"] = _text(report)
    return report


def earliest_proved_miss(
    opening: SpiderState,
    actions,
    score: int,
    *,
    high: int,
    low: int,
    time_limit_s: float,
    max_unique: int,
    rss_abort_mb: float,
) -> dict:
    """Walk prefixes from ``high`` down to ``low``.

    The result's earliest index is the smallest prefix this budget proves
    cannot reach the score. The walk stops at the first prefix it does not
    prove, and that prefix stays open.
    """

    if low > high:
        raise ValueError("low is above high")
    reports = []
    earliest = None
    for index in range(int(high), int(low) - 1, -1):
        report = prove_prefix_against_score(
            opening,
            actions,
            index,
            score,
            time_limit_s=time_limit_s,
            max_unique=max_unique,
            rss_abort_mb=rss_abort_mb,
        )
        reports.append(report)
        if report["misses"]:
            earliest = index
            continue
        break
    return {
        "score": int(score),
        "earliest_index": earliest,
        "reports": reports,
        "open_index": None if reports[-1]["misses"] else reports[-1]["index"],
    }


def _text(report: dict) -> str:
    score = int(report["score"])
    index = int(report["index"])
    if report["misses"]:
        return (
            f"No corrected-cost game at or below {score} "
            f"contains the first {index} actions of this route."
        )
    if report["solved"]:
        return (
            f"A completion costing {report['solution_g']} reaches total "
            f"{report['total_g']}, at or below {score}."
        )
    return (
        f"Stop {report['stop_reason']} does not prove that action {index} "
        f"misses score {score}."
    )
