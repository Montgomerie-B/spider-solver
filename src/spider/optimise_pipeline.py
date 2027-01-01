"""One Optimise run: find from move 1, widen the best route, then prove.

The Play Lab button asks, when a verified game exists, whether to resume
that game or to search from the deal. After that choice the worker runs
without another question. A scratch search does not read a stored game.
The game it finds is the route it improves, and the proof ceiling is that
cost minus one. A resume search keeps a stored game that costs the same or
less. The proof search proves a minimum only when it finishes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from spider.opening_search import OPENING_CEILING, replayed_incumbent_cost


WIDENER_DEAL = "4925153"


def known_solution_cost(deal_id: str, campaign_state: Optional[dict] = None) -> Optional[int]:
    """Cheapest verified cost already on disk for this deal."""

    costs = []
    replayed = replayed_incumbent_cost(str(deal_id))
    if replayed is not None:
        costs.append(int(replayed))
    best = (campaign_state or {}).get("best") or {}
    if best.get("verified") and best.get("g") is not None:
        costs.append(int(best["g"]))
    return min(costs) if costs else None


def proof_incumbent(deal_id: str, found_cost: Optional[int]) -> Optional[int]:
    """Ceiling source for the proof phase.

    A replayed game that costs the same or less stays tighter than a find.
    """

    replayed = replayed_incumbent_cost(str(deal_id))
    if found_cost is None:
        return replayed
    found = int(found_cost)
    if replayed is None:
        return found
    return min(int(replayed), found)


def initial_phase(source: str) -> str:
    return "find" if str(source) == "scratch" else "improve"


def _wait_until_run(campaign) -> str:
    """Hold between phases while the button says pause. Stop and the clock still end the run."""

    import time

    from spider.unattended_optimiser import read_control

    while True:
        control = read_control(campaign.directory)
        command = str(control.get("command") or "stop")
        if command == "stop":
            campaign.campaign["phase"] = "stopped"
            campaign.log("Stop requested. No further job will start.")
            return "stop"
        if command == "pause":
            if campaign.campaign.get("phase") != "paused":
                campaign.campaign["phase"] = "paused"
                campaign.log("Paused after the current attempt. No new job has started.")
            else:
                campaign.write_state()
            time.sleep(0.4)
            continue
        if campaign.run_expired(control):
            campaign.campaign["phase"] = "finished"
            campaign.log("Campaign duration elapsed. No further job started.")
            return "expired"
        return "run"


def _store_phase(campaign, pipeline: dict, phase: str) -> dict:
    from spider.autonomous_solve_campaign import atomic_write_json
    from spider.unattended_optimiser import read_control

    updated = dict(pipeline)
    updated["phase"] = phase
    control = read_control(campaign.directory)
    control["pipeline"] = updated
    atomic_write_json(campaign.directory / "control.json", control)
    campaign.campaign["pipeline_phase"] = phase
    campaign.save()
    return updated


def stage_replayed_game(campaign, deal_id: str) -> Optional[Path]:
    """Copy a replayed game into this campaign so the widener can adopt it.

    The file in ``solutions/`` is read and left unchanged.
    """

    from spider.opening_search import REPLAYED_INCUMBENT_FILES

    item = REPLAYED_INCUMBENT_FILES.get(str(deal_id))
    if item is None:
        return None
    relative, cost = item
    source = Path(campaign.root) / relative
    if not source.is_file():
        return None
    destination = campaign.directory / "verified" / source.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.is_file():
        destination.write_bytes(source.read_bytes())
        campaign.log(
            f"Staged the replayed {int(cost)} for the route widener. "
            "The solutions file was not changed."
        )
    return destination


def _scratch(pipeline: dict) -> bool:
    return str(pipeline.get("source") or "") == "scratch"


def store_found_game(
    campaign,
    deal_id: str,
    actions: list,
    cost: int,
    *,
    isolated: bool = False,
) -> Optional[Path]:
    """Keep a from-move-1 game.

    A scratch search keeps its own game even when a stored game costs less.
    A resume search keeps a stored game that costs the same or less.
    """

    if not isolated:
        replayed = replayed_incumbent_cost(str(deal_id))
        if replayed is not None and int(cost) >= int(replayed):
            campaign.log(
                f"Found a game at {int(cost)}. The replayed {int(replayed)} stays the route. "
                f"The proof ceiling stays {int(replayed) - 1}."
            )
            return None
    from spider.research_actions import format_moves_text

    directory = campaign.directory / "verified"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{deal_id}_assisted_{int(cost)}.moves"
    if not path.is_file():
        header = (
            f"# From-move-1 find for deal {deal_id}. "
            f"Corrected MW={int(cost)}. Not a proved minimum.\n"
        )
        path.write_text(
            format_moves_text(list(actions), header=header),
            encoding="utf-8",
            newline="\n",
        )
    campaign.campaign["found_game_path"] = str(path)
    campaign.log(
        f"Found a game at {int(cost)}. It is the route to improve. "
        "This is not a proof that it is minimum."
    )
    return path


def _found_cost(campaign) -> Optional[int]:
    found = campaign.campaign.get("finder_result") or {}
    if not found.get("solved") or found.get("solution_g") is None:
        return None
    return int(found["solution_g"])


def _finder_progress(campaign):
    import time

    last = {"at": 0.0}

    def progress(result) -> None:
        now = time.monotonic()
        if now - last["at"] < 5.0:
            return
        last["at"] = now
        campaign.log(
            "Still searching from move 1. "
            f"{int(result.unique)} states, {int(result.expanded)} expanded, "
            f"deepest cost {result.max_g}. No game yet. "
            "No stored game is in this search.",
            persist=False,
        )

    return progress


def _race_progress(campaign):
    import time

    last = {"at": 0.0, "trimmed": False}

    def progress(snapshot) -> None:
        if snapshot.trimmed and not last["trimmed"]:
            last["trimmed"] = True
            campaign.log(
                "The race dropped stored dead ends to stay within memory. "
                "It is the same search, not a found game."
            )
        now = time.monotonic()
        if now - last["at"] < 5.0:
            return
        last["at"] = now
        campaign.log(
            "Racing for a first game from move 1. "
            f"Tried {int(snapshot.nodes)} positions, depth {int(snapshot.depth)}, "
            f"cost {int(snapshot.g)}, face-down {int(snapshot.face_down)}, "
            f"longest run {int(snapshot.longest_run)}, "
            f"foundations {int(snapshot.foundations)}, "
            f"stock {int(snapshot.stock)}. "
            "No game yet. No stored game is in this search.",
            persist=False,
        )

    return progress


def _race_control(campaign):
    """Pause, stop, and the campaign clock, checked from inside the race."""

    import time

    from spider.unattended_optimiser import read_control

    def poll():
        while True:
            control = read_control(campaign.directory)
            command = str(control.get("command") or "stop")
            if command == "stop":
                return "stop"
            if campaign.run_expired(control):
                return "expired"
            if command == "pause":
                if campaign.campaign.get("phase") != "paused":
                    campaign.campaign["phase"] = "paused"
                    campaign.log(
                        "Paused during the race for a first game. "
                        "No stored game is in this search."
                    )
                else:
                    campaign.write_state()
                time.sleep(0.4)
                continue
            if campaign.campaign.get("phase") == "paused":
                campaign.campaign["phase"] = "finding"
                campaign.log("The race for a first game has resumed.")
            return None

    return poll


def _run_finder(campaign, pipeline: dict) -> str:
    import time

    from spider.deal import load_deal
    from spider.engine import SpiderState
    from spider.opening_finder import find_from_opening
    from spider.search_spill import FrontierSpill
    from spider.unattended_optimiser import DISK_IDENTITY_CAP, attempt_budget, read_control

    deal_id = str(pipeline["deal_id"])
    deal_path = Path(str(pipeline["deal_path"]))
    opening = SpiderState.from_cards(load_deal(deal_path))
    spill = campaign.directory / "opening" / "finder-frontier.sqlite"
    campaign.campaign["deal_id"] = deal_id
    campaign.campaign["phase"] = "finding"
    campaign.log(
        f"Racing deal {deal_id} from move 1 for a first game, however long. "
        "That game is not a minimum. The admissible remainder is not a prune. "
        "No stored game is in this search."
    )
    stored_frontier = FrontierSpill.peek(spill)
    if stored_frontier and stored_frontier.get("resumable"):
        campaign.log(
            "A stored best-first frontier is left unused. "
            "This search races for a first game. It is not a found game."
        )

    def record_found(found: dict) -> Optional[str]:
        campaign.campaign["finder_result"] = {
            "stop_reason": found["stop_reason"],
            "solved": found["solved"],
            "solution_g": found["solution_g"],
            "proof": False,
            "found_ceiling": found["found_ceiling"],
            "proof_ceiling": found["proof_ceiling"],
            "ceiling_kind": found["ceiling_kind"],
            "unique": found.get("unique"),
            "method": found.get("method") or "best-first",
        }
        if found["solved"]:
            store_found_game(
                campaign,
                deal_id,
                found["solution_actions"],
                int(found["solution_g"]),
                isolated=_scratch(pipeline),
            )
            return "improve"
        return None

    while True:
        gate = _wait_until_run(campaign)
        if gate != "run":
            return gate
        campaign.campaign["phase"] = "finding"
        control = read_control(campaign.directory)
        settings = campaign.campaign.get("settings") or control.get("settings") or {}
        resources = campaign.campaign.get("resources") or {}
        budget = attempt_budget(control, float(settings.get("attempt_time_limit_s") or 0))
        unique_cap = int(resources.get("effective_max_unique") or settings.get("max_unique") or 1)
        if bool(settings.get("unlimited")):
            unique_cap = max(unique_cap, DISK_IDENTITY_CAP)
        replayed = None if _scratch(pipeline) else replayed_incumbent_cost(deal_id)
        from spider.opening_racer import race_from_opening

        raced = race_from_opening(
            opening,
            time_limit_s=float(budget["applied_time_limit_s"]),
            max_nodes=max(1, unique_cap),
            rss_abort_mb=float(resources.get("effective_rss_mb") or settings.get("requested_rss_mb") or 512),
            cost_ceiling=int(pipeline.get("cost_ceiling") or OPENING_CEILING),
            replayed_cost=replayed,
            should_stop=_race_control(campaign),
            progress=_race_progress(campaign),
        )
        recorded = record_found(raced)
        if recorded:
            return recorded
        reason = str(raced.get("stop_reason") or "")
        if reason == "stop":
            campaign.campaign["phase"] = "stopped"
            campaign.log("Stop requested. No further job will start.")
            return "stop"
        if reason == "expired":
            campaign.campaign["phase"] = "finished"
            campaign.log("Campaign duration elapsed. No further job started.")
            return "expired"
        if reason == "complete":
            if _scratch(pipeline):
                campaign.log(
                    "No game found from move 1 (complete). "
                    "A stored solution is not used."
                )
                _store_phase(campaign, pipeline, "finished")
                return "finished"
            if replayed is None:
                campaign.log(
                    "No game found from move 1 (complete). "
                    "There is no route to widen. The proof search follows. This is not a proof."
                )
            else:
                campaign.log(
                    f"No game found from move 1 (complete). "
                    f"The replayed {int(replayed)} stays the route. This is not a proof."
                )
            return "improve"
        if reason != "fallback":
            campaign.log(
                "The race is still looking for a first game. "
                "No stored game is in this search."
            )
            continue
        campaign.log(
            "The race stopped without a game. No further suit build or turn "
            "was visible inside its limit, or the position budget was used. "
            "The best-first search takes the next attempt. "
            "Open states stay on disk. This is not a found game."
        )
        break

    campaign.log(
        f"Searching deal {deal_id} from move 1 until a complete game is found. "
        "That game is not a minimum. The admissible remainder is not a prune. "
        "A memory, identity, or time stop stores the frontier and the same search continues. "
        "Open states stay on disk. "
        "No stored game is used before that game."
    )
    stalls = 0
    last_unique = None
    while True:
        gate = _wait_until_run(campaign)
        if gate != "run":
            return gate
        campaign.campaign["phase"] = "finding"
        control = read_control(campaign.directory)
        settings = campaign.campaign.get("settings") or control.get("settings") or {}
        resources = campaign.campaign.get("resources") or {}
        budget = attempt_budget(control, float(settings.get("attempt_time_limit_s") or 0))
        unique_cap = int(resources.get("effective_max_unique") or settings.get("max_unique") or 1)
        if bool(settings.get("unlimited")):
            unique_cap = max(unique_cap, DISK_IDENTITY_CAP)
        stored = FrontierSpill.peek(spill)
        if stored and stored.get("resumable") and not stored.get("paged"):
            campaign.log(
                "The stored frontier is being prepared so open states stay on disk. "
                "This can take a while. It is the same search, not a found game."
            )
        if (
            last_unique is not None
            and stored
            and stored.get("resumable")
            and int(stored.get("unique") or 0) >= unique_cap
        ):
            unique_cap = min(DISK_IDENTITY_CAP, max(unique_cap + 1, int(stored["unique"]) + 1))
        replayed = None if _scratch(pipeline) else replayed_incumbent_cost(deal_id)
        found = find_from_opening(
            opening,
            time_limit_s=float(budget["applied_time_limit_s"]),
            max_unique=unique_cap,
            rss_abort_mb=float(resources.get("effective_rss_mb") or settings.get("requested_rss_mb") or 512),
            cost_ceiling=int(pipeline.get("cost_ceiling") or OPENING_CEILING),
            replayed_cost=replayed,
            spill_dir=str(spill),
            progress=_finder_progress(campaign),
        )
        campaign.campaign["finder_result"] = {
            "stop_reason": found["stop_reason"],
            "solved": found["solved"],
            "solution_g": found["solution_g"],
            "proof": False,
            "found_ceiling": found["found_ceiling"],
            "proof_ceiling": found["proof_ceiling"],
            "ceiling_kind": found["ceiling_kind"],
            "unique": found.get("unique"),
        }
        if found["solved"]:
            store_found_game(
                campaign,
                deal_id,
                found["solution_actions"],
                int(found["solution_g"]),
                isolated=_scratch(pipeline),
            )
            return "improve"
        reason = str(found.get("stop_reason") or "")
        if reason == "complete":
            if _scratch(pipeline):
                campaign.log(
                    "No game found from move 1 (complete). "
                    "A stored solution is not used."
                )
                _store_phase(campaign, pipeline, "finished")
                return "finished"
            if replayed is None:
                campaign.log(
                    "No game found from move 1 (complete). "
                    "There is no route to widen. The proof search follows. This is not a proof."
                )
            else:
                campaign.log(
                    f"No game found from move 1 (complete). "
                    f"The replayed {int(replayed)} stays the route. This is not a proof."
                )
            return "improve"
        unique = found.get("unique")
        if unique is not None and last_unique is not None and int(unique) <= int(last_unique):
            stalls += 1
        else:
            stalls = 0
        last_unique = unique
        campaign.log(
            f"The from-move-1 search hit {reason} at {unique} states. "
            "The stored frontier continues. Open states stay on disk. "
            "This is not a finished search, "
            "and no stored game is used yet."
        )
        if stalls >= 2:
            campaign.log(
                "The from-move-1 search is waiting for memory before it continues. "
                "No stored game is used yet."
            )
            import gc

            from spider.research_actions import release_unused_working_set

            gc.collect()
            release_unused_working_set()
            time.sleep(5)
            stalls = 0


def install_isolated_route(campaign, moves_path: Path, deal_path: Path) -> None:
    """Use one found game as the only route. Stored solutions are not loaded."""

    from spider.deal import load_deal
    from spider.engine import SpiderState
    from spider.incumbent_suffix import authenticate_moves_path

    opening = SpiderState.from_cards(load_deal(deal_path))
    route = authenticate_moves_path(
        opening,
        Path(moves_path),
        label="found",
        root=campaign.root,
    )
    route["label"] = str(int(route["g"]))
    campaign.opening = opening
    campaign.routes = [route]
    campaign.isolated = True
    cost = int(route["g"])
    campaign.campaign["best"] = {
        "g": cost,
        "path": str(moves_path),
        "path_hash16": route["path_hash16"],
        "verified": True,
        "source": "find",
    }
    campaign.campaign["incumbent_g"] = cost
    campaign.campaign["ceiling"] = cost - 1
    campaign.log(
        f"The game found from move 1 costs {cost}. "
        "That game is the route to improve. No stored solution was loaded."
    )


def _run_improve(campaign, pipeline: dict) -> str:
    deal_id = str(pipeline["deal_id"])
    if deal_id != WIDENER_DEAL:
        campaign.log(
            "Prefix widening follows a verified route of deal 4925153. "
            "The proof search is the next step for this deal."
        )
        return "prove"
    from spider.unattended_optimiser import run_route_widener

    if _scratch(pipeline):
        raw = campaign.campaign.get("found_game_path")
        if not raw:
            campaign.log("No game was found from move 1. A stored solution is not used.")
            return "finished"
        campaign.campaign["phase"] = "improving"
        campaign.log(
            "Widening the game found from move 1. "
            "No stored solution was loaded. "
            "A cheaper replay of that game replaces it. "
            "Finishing these prefixes is not a proof of the minimum."
        )
        outcome = run_route_widener(
            campaign,
            isolated_moves=Path(raw),
            deal_path=Path(str(pipeline["deal_path"])),
        )
    else:
        stage_replayed_game(campaign, deal_id)
        campaign.campaign["phase"] = "improving"
        campaign.log(
            "Widening prefixes of the best verified route. "
            "A cheaper replay replaces it. Finishing these prefixes is not a proof of the minimum."
        )
        outcome = run_route_widener(campaign)
    if outcome == "exhausted":
        campaign.log(
            "The widened prefixes are finished. "
            "The proof search now starts from move 1 under the best ceiling. "
            "It proves a minimum only if it finishes. "
            "A time, unique, or memory stop does not."
        )
        return "prove"
    return outcome


def _run_prove(campaign, pipeline: dict) -> str:
    from spider.opening_search import run_opening_campaign
    from spider.unattended_optimiser import read_control

    deal_id = str(pipeline["deal_id"])
    found_cost = _found_cost(campaign)
    if _scratch(pipeline):
        incumbent = found_cost
    else:
        incumbent = proof_incumbent(deal_id, found_cost)
        best = campaign.campaign.get("best") or {}
        if best.get("verified") and best.get("g") is not None:
            verified = int(best["g"])
            incumbent = verified if incumbent is None else min(int(incumbent), verified)
    campaign.campaign["phase"] = "proving"
    opening = {
        "deal_id": deal_id,
        "deal_path": str(pipeline["deal_path"]),
        "cost_ceiling": int(pipeline.get("cost_ceiling") or OPENING_CEILING),
    }
    if _scratch(pipeline):
        opening["ignore_replayed"] = True
    if incumbent is not None:
        opening["incumbent_cost"] = int(incumbent)
    control = read_control(campaign.directory)
    code = run_opening_campaign(campaign, opening, control.get("settings") or {})
    if code:
        return "failed"
    if (campaign.campaign.get("opening_result") or {}).get("proof"):
        return "finished"
    return "prove"


def run_pipeline(campaign, pipeline: dict) -> int:
    """Run the recorded phase, then the phases that follow it, until a stop."""

    if not isinstance(pipeline, dict) or not pipeline.get("deal_path") or not pipeline.get("deal_id"):
        campaign.campaign["phase"] = "failed"
        campaign.log("Optimise pipeline is missing the deal.")
        return 1
    from spider.unattended_optimiser import read_control

    control = read_control(campaign.directory)
    try:
        campaign.apply_settings(control.get("settings") or {})
    except Exception as exc:
        campaign.campaign["phase"] = "failed"
        campaign.log(f"Optimise pipeline rejected its settings: {type(exc).__name__}: {exc}")
        return 1
    phase = str(pipeline.get("phase") or initial_phase(str(pipeline.get("source") or "scratch")))
    if str(pipeline.get("source") or "") == "resume" and phase == "find":
        phase = "improve"
    try:
        while phase in {"find", "improve", "prove"}:
            gate = _wait_until_run(campaign)
            if gate != "run":
                return 0
            pipeline = _store_phase(campaign, pipeline, phase)
            if phase == "find":
                phase = _run_finder(campaign, pipeline)
            elif phase == "improve":
                phase = _run_improve(campaign, pipeline)
                if phase not in {"find", "improve", "prove"}:
                    return 1 if phase == "failed" else 0
            else:
                phase = _run_prove(campaign, pipeline)
                stored = "finished" if phase == "finished" else "prove"
                pipeline = _store_phase(campaign, pipeline, stored)
                return 1 if phase == "failed" else 0
        return 0
    except Exception:
        import traceback

        campaign.campaign["phase"] = "failed"
        try:
            campaign.log("Optimise pipeline failed.\n" + traceback.format_exc())
        except OSError:
            return 1
        return 1
