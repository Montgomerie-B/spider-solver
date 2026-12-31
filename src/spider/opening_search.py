"""Cost-ordered search from the opening of one deal.

The 4925153 widener is a different entry. This search does not play a
published route. A replayed cost, when the file is on disk, is only a
ceiling. An explicit incumbent can lower that ceiling and cannot raise it.
A time, unique, or memory stop is not a proof.
"""

from __future__ import annotations

from pathlib import Path

from spider.checked_options import order_by_checked_options
from spider.engine import SpiderState
from spider.endgame_exact import endgame_is_small, proof_remaining, prove_small_endgame
from spider.metrics import replay_actions
from spider.packed_state import pack_state, pack_whole_game_identity, unpack_state
from spider.research_actions import all_legal_actions
from spider.search_kernel import SearchLimits, reconstruct_path, run_search

VERIFIED_INCUMBENT_DEAL = "4925153"
OPENING_CEILING = 300
# Replay-checked complete game in this checkout. Ceiling for a proof search
# is this cost minus one. The Play Lab button still uses the route widener.
REPLAYED_INCUMBENT_FILES = {
    "4925153": ("solutions/4925153_assisted_135.moves", 135),
}


def has_verified_incumbent(deal_id: str) -> bool:
    return str(deal_id) == VERIFIED_INCUMBENT_DEAL


def replayed_incumbent_cost(deal_id: str) -> int | None:
    """Cost of the replay-checked game for an opening proof search.

    ``has_verified_incumbent`` still means the Play Lab button widens a
    route. This cost is separate: it only lowers the proof ceiling.
    A missing file leaves the ceiling at the caller's hard cap.
    """

    item = REPLAYED_INCUMBENT_FILES.get(str(deal_id))
    if item is None:
        return None
    relative, cost = item
    path = Path(__file__).resolve().parents[2] / relative
    if not path.is_file():
        return None
    return int(cost)


def search_from_opening(
    opening: SpiderState,
    *,
    time_limit_s: float,
    max_unique: int,
    rss_abort_mb: float,
    cost_ceiling: int = OPENING_CEILING,
    incumbent_cost: int | None = None,
    spill_dir: str | None = None,
) -> dict:
    """Search from move 0 on one proof lane.

    The lane order is ``g + h``. The prune is ``g + h > ceiling``. ``h`` is
    the admissible remainder, and a proved small ending may raise it.
    ``incumbent_cost`` selects a ceiling of ``incumbent_cost - 1``.
    ``harvest_slack`` 0 keeps a found win and rejects only strictly dearer
    arrivals. Checked options reorder legal moves and do not remove any.
    """

    if incumbent_cost is None:
        ceiling = int(cost_ceiling)
        kind = "admissible_cap"
    else:
        ceiling = int(incumbent_cost) - 1
        if cost_ceiling is not None:
            ceiling = min(ceiling, int(cost_ceiling))
        kind = "admissible_incumbent"

    if endgame_is_small(opening):
        prove_small_endgame(opening)

    def bound(state: SpiderState, g: int) -> int:
        return proof_remaining(state)

    def lane_keys(state: SpiderState, g: int) -> dict:
        h = int(bound(state, g))
        return {"proof": (int(g) + h, h, int(g))}

    store = pack_state(opening)
    kr = run_search(
        [{"g": 0, "ordered_digest": store.hex()}],
        limits=SearchLimits(
            max_unique=int(max_unique),
            time_limit_s=float(time_limit_s),
            rss_abort_mb=float(rss_abort_mb),
            cost_ceiling=ceiling,
            harvest_slack=0,
            spill_dir=spill_dir,
        ),
        identity_fn=pack_whole_game_identity,
        store_fn=pack_state,
        unpack_fn=unpack_state,
        lane_names=("proof",),
        lane_keys_fn=lane_keys,
        is_terminal=lambda state: state.is_solved(),
        actions_fn=all_legal_actions,
        action_order=order_by_checked_options,
        lower_bound_fn=bound,
        representation="compact",
    )
    solved = False
    solution_g = None
    actions = []
    replay_ok = False
    if kr.terminals:
        best = min(kr.terminals, key=lambda item: (int(item["g"]), str(item["store"])))
        solution_g = int(best["g"])
        actions = reconstruct_path(kr.nodes, int(best["node"]))
        end = opening.clone()
        try:
            replay_g = replay_actions(end, actions)
        except Exception:
            replay_ok = False
        else:
            replay_ok = replay_g == solution_g and end.is_solved()
            solved = replay_ok
    proof = kr.stop_reason == "complete" or (
        kr.stop_reason == "harvested" and solved
    )
    return {
        "stop_reason": kr.stop_reason,
        "unique": kr.unique,
        "expanded": kr.expanded,
        "solved": solved,
        "solution_g": solution_g,
        "solution_actions": actions,
        "replay_ok": replay_ok,
        "closed_g": kr.closed_g,
        "cost_ceiling": ceiling,
        "ceiling_kind": kind,
        "proof": proof,
        "lanes": ["proof"],
        "lower_bound_prunes": kr.lower_bound_prunes,
    }


def run_opening_campaign(campaign, opening: dict, settings: dict) -> int:
    """Run one opening search. Does not authenticate the 4925153 seed."""

    from spider.deal import load_deal

    deal_path = Path(str(opening["deal_path"]))
    deal_id = str(opening.get("deal_id") or deal_path.stem)
    campaign.apply_settings(settings or {})
    campaign.campaign["deal_id"] = deal_id
    campaign.campaign["phase"] = "running"
    campaign.log(
        f"Opening search from move 1 for deal {deal_id}. "
        "The packaged 140 seed is not used."
    )
    replayed = None if opening.get("ignore_replayed") else replayed_incumbent_cost(deal_id)
    explicit = opening.get("incumbent_cost")
    incumbent = replayed
    if explicit is not None:
        explicit = int(explicit)
        incumbent = explicit if incumbent is None else min(int(incumbent), explicit)
    if incumbent is not None:
        if replayed is not None and int(incumbent) == int(replayed):
            campaign.log(
                f"Replayed incumbent {incumbent} sets the proof ceiling to {incumbent - 1}. "
                "A finished search with no win would prove that no cheaper game exists. "
                "A time, unique, or memory stop does not."
            )
        else:
            campaign.log(
                f"Incumbent {incumbent} sets the proof ceiling to {incumbent - 1}. "
                "A finished search with no win would prove that no cheaper game exists. "
                "A time, unique, or memory stop does not."
            )
    chosen = campaign.campaign["settings"]
    resources = campaign.campaign["resources"]
    spill = campaign.directory / "opening" / "frontier.sqlite"
    try:
        result = search_from_opening(
            SpiderState.from_cards(load_deal(deal_path)),
            time_limit_s=float(chosen["attempt_time_limit_s"]),
            max_unique=int(chosen["max_unique"]),
            rss_abort_mb=float(resources["effective_rss_mb"]),
            cost_ceiling=int(opening.get("cost_ceiling") or OPENING_CEILING),
            incumbent_cost=incumbent,
            spill_dir=str(spill),
        )
    except Exception as exc:
        campaign.campaign["phase"] = "failed"
        campaign.log(f"Opening search failed: {type(exc).__name__}: {exc}")
        return 1
    campaign.campaign["phase"] = "finished"
    campaign.campaign["opening_result"] = {
        "stop_reason": result["stop_reason"],
        "unique": result["unique"],
        "expanded": result["expanded"],
        "solved": result["solved"],
        "solution_g": result["solution_g"],
        "replay_ok": result["replay_ok"],
        "closed_g": result["closed_g"],
        "cost_ceiling": result["cost_ceiling"],
        "ceiling_kind": result["ceiling_kind"],
        "proof": result["proof"],
        "action_count": len(result["solution_actions"]),
        "lower_bound_prunes": result["lower_bound_prunes"],
    }
    if result["proof"] and result["solved"]:
        text = (
            f"Minimum win under ceiling {result['cost_ceiling']} "
            f"is g={result['solution_g']}."
        )
    elif result["proof"]:
        text = f"No win exists at cost <= {result['cost_ceiling']}."
    elif result["solved"]:
        text = (
            f"Found a win at g={result['solution_g']}. "
            f"Stop {result['stop_reason']} is not a proof that it is minimum."
        )
    else:
        text = (
            f"Opening search stopped: {result['stop_reason']}. "
            "This is not a proof."
        )
    campaign.log(text)
    return 0
