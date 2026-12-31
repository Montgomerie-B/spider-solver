"""Optimise runs find, then the route widener, then the proof search."""

from __future__ import annotations

import ast
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SOLUTION_135 = ROOT / "solutions" / "4925153_assisted_135.moves"


def _columns(*runs, foundations=None, stock=None):
    from spider.engine import Column, SpiderState

    cols = [Column([], list(run)) for run in runs]
    while len(cols) < 10:
        cols.append(Column([], []))
    return SpiderState(cols, list(stock or []), list(foundations or []))


def _ka(suit: str):
    from spider.cards import Card

    return [Card(suit, rank) for rank in range(13, 0, -1)]


def _near_win():
    foundations = [_ka(suit) for suit in ("s", "h", "d", "c", "s", "h", "d")]
    left = _ka("c")
    return _columns(left[:10], left[10:], foundations=foundations, stock=[])


def _campaign(tmp_path, name="camp"):
    from spider.unattended_optimiser import OptimiserCampaign

    return OptimiserCampaign(
        tmp_path / name,
        root=ROOT,
        dialog_directory=tmp_path / "dialog",
    )


def _write_control(directory: Path, pipeline: dict, **settings) -> None:
    from spider.autonomous_solve_campaign import atomic_write_json

    payload = {
        "command": "run",
        "run_started_at": time.time(),
        "settings": {
            "unlimited": False,
            "campaign_duration_s": 60.0,
            "attempt_time_limit_s": 5.0,
            "requested_rss_mb": 512.0,
            "max_unique": 40,
            **settings,
        },
        "pipeline": pipeline,
    }
    atomic_write_json(directory / "control.json", payload)


def test_a_worse_find_does_not_replace_the_replayed_135():
    from spider.optimise_pipeline import proof_incumbent

    assert proof_incumbent("4925153", None) == 135
    assert proof_incumbent("4925153", 158) == 135
    assert proof_incumbent("4925153", 135) == 135
    assert proof_incumbent("4925153", 120) == 120
    assert proof_incumbent("fixture", 4) == 4


def test_store_found_game_keeps_a_cheaper_line_in_the_campaign_only(tmp_path):
    from spider.optimise_pipeline import store_found_game

    before = SOLUTION_135.read_bytes()
    campaign = _campaign(tmp_path)
    worse = store_found_game(campaign, "4925153", [("deal",)], 158)
    assert worse is None
    assert not (campaign.directory / "verified" / "4925153_assisted_158.moves").exists()
    better = store_found_game(campaign, "4925153", [("deal",)], 120)
    assert better is not None
    assert better.parent == campaign.directory / "verified"
    assert "Not a proved minimum" in better.read_text(encoding="utf-8")
    assert SOLUTION_135.read_bytes() == before
    assert not (ROOT / "solutions" / "4925153_assisted_120.moves").exists()


def test_scratch_on_a_near_win_finds_a_game_and_then_proves_the_ceiling(tmp_path, monkeypatch):
    from spider.engine import SpiderState
    from spider.optimise_pipeline import run_pipeline

    near = _near_win()
    monkeypatch.setattr(SpiderState, "from_cards", staticmethod(lambda cards: near))
    monkeypatch.setattr("spider.deal.load_deal", lambda path: ["marker"])
    campaign = _campaign(tmp_path)
    deal = tmp_path / "deal.txt"
    deal.write_text("marker\n", encoding="utf-8")
    pipeline = {
        "deal_id": "fixture",
        "deal_path": str(deal),
        "source": "scratch",
        "phase": "find",
        "cost_ceiling": 20,
    }
    _write_control(campaign.directory, pipeline)
    code = run_pipeline(campaign, pipeline)
    assert code == 0
    found = campaign.campaign["finder_result"]
    assert found["solved"] is True
    assert found["solution_g"] == 1
    assert found["proof"] is False
    proved = campaign.campaign["opening_result"]
    assert proved["cost_ceiling"] == 0
    assert proved["ceiling_kind"] == "admissible_incumbent"
    assert proved["proof"] is True
    assert proved["solved"] is False
    activity = "\n".join(campaign.campaign["activity"])
    assert "from move 1" in activity
    assert "Prefix widening follows a verified route of deal 4925153." in activity
    assert "No win exists at cost <= 0." in activity
    stored = json.loads((campaign.directory / "control.json").read_text(encoding="utf-8"))
    assert stored["pipeline"]["phase"] == "finished"


def test_resume_skips_the_finder_and_proves_after_the_route_is_exhausted(tmp_path, monkeypatch):
    from spider.optimise_pipeline import run_pipeline

    calls = []

    def fail_find(*args, **kwargs):
        raise AssertionError("resume must not search from move 1 first")

    def widen(campaign):
        calls.append("widen")
        return "exhausted"

    def prove(campaign, opening, settings):
        calls.append(("prove", dict(opening)))
        campaign.campaign["opening_result"] = {"proof": False, "solved": False}
        campaign.campaign["phase"] = "finished"
        return 0

    monkeypatch.setattr("spider.opening_finder.find_from_opening", fail_find)
    monkeypatch.setattr("spider.unattended_optimiser.run_route_widener", widen)
    monkeypatch.setattr("spider.opening_search.run_opening_campaign", prove)
    campaign = _campaign(tmp_path, "resume")
    pipeline = {
        "deal_id": "4925153",
        "deal_path": str(ROOT / "deals" / "4925153.txt"),
        "source": "resume",
        "phase": "improve",
        "cost_ceiling": 300,
    }
    _write_control(campaign.directory, pipeline)
    before = SOLUTION_135.read_bytes()
    code = run_pipeline(campaign, pipeline)
    assert code == 0
    assert calls[0] == "widen"
    assert calls[1][0] == "prove"
    assert calls[1][1]["incumbent_cost"] == 135
    assert SOLUTION_135.read_bytes() == before
    staged = campaign.directory / "verified" / "4925153_assisted_135.moves"
    assert staged.is_file()
    assert staged.read_bytes() == before
    activity = "\n".join(campaign.campaign["activity"])
    assert "The proof search now starts from move 1" in activity


def test_a_scratch_find_optimises_its_own_game_and_ignores_the_135(tmp_path, monkeypatch):
    from spider.optimise_pipeline import run_pipeline

    def find(*args, **kwargs):
        assert kwargs.get("replayed_cost") is None
        return {
            "stop_reason": "solved",
            "solved": True,
            "solution_g": 158,
            "solution_actions": [("deal",)],
            "proof": False,
            "found_ceiling": 157,
            "proof_ceiling": 157,
            "ceiling_kind": "found_game",
        }

    seen = {}

    def widen(campaign, isolated_moves=None, deal_path=None):
        seen["isolated_moves"] = None if isolated_moves is None else Path(isolated_moves)
        return "exhausted"

    def prove(campaign, opening, settings):
        seen["opening"] = dict(opening)
        campaign.campaign["opening_result"] = {"proof": False}
        return 0

    monkeypatch.setattr("spider.opening_finder.find_from_opening", find)
    monkeypatch.setattr("spider.unattended_optimiser.run_route_widener", widen)
    monkeypatch.setattr("spider.opening_search.run_opening_campaign", prove)
    campaign = _campaign(tmp_path, "worse")
    pipeline = {
        "deal_id": "4925153",
        "deal_path": str(ROOT / "deals" / "4925153.txt"),
        "source": "scratch",
        "phase": "find",
        "cost_ceiling": 300,
    }
    _write_control(campaign.directory, pipeline)
    before = SOLUTION_135.read_bytes()
    code = run_pipeline(campaign, pipeline)
    assert code == 0
    assert seen["opening"]["incumbent_cost"] == 158
    assert seen["opening"]["ignore_replayed"] is True
    found = campaign.directory / "verified" / "4925153_assisted_158.moves"
    assert found.is_file()
    assert seen["isolated_moves"] == found
    assert not (campaign.directory / "verified" / "4925153_assisted_135.moves").exists()
    assert SOLUTION_135.read_bytes() == before
    assert not (ROOT / "solutions" / "4925153_assisted_158.moves").exists()
    activity = "\n".join(campaign.campaign["activity"])
    assert "No stored solution was loaded." in activity
    assert "replayed" not in activity
    assert "135" not in activity


def test_a_memory_stop_keeps_searching_until_a_game(tmp_path, monkeypatch):
    from spider.optimise_pipeline import run_pipeline

    calls = {"find": 0, "widen": 0}

    def find(*args, **kwargs):
        calls["find"] += 1
        if calls["find"] == 1:
            return {
                "stop_reason": "rss abort",
                "unique": 1000,
                "solved": False,
                "solution_g": None,
                "solution_actions": [],
                "proof": False,
                "found_ceiling": None,
                "proof_ceiling": 134,
                "ceiling_kind": "replayed_incumbent",
            }
        return {
            "stop_reason": "solved",
            "unique": 1200,
            "solved": True,
            "solution_g": 158,
            "solution_actions": [("deal",)],
            "proof": False,
            "found_ceiling": 157,
            "proof_ceiling": 134,
            "ceiling_kind": "replayed_incumbent",
        }

    def widen(campaign, isolated_moves=None, deal_path=None):
        calls["widen"] += 1
        calls["isolated"] = isolated_moves is not None
        return "exhausted"

    def prove(campaign, opening, settings):
        campaign.campaign["opening_result"] = {"proof": False}
        return 0

    monkeypatch.setattr("spider.opening_finder.find_from_opening", find)
    monkeypatch.setattr("spider.unattended_optimiser.run_route_widener", widen)
    monkeypatch.setattr("spider.opening_search.run_opening_campaign", prove)
    campaign = _campaign(tmp_path, "continue")
    pipeline = {
        "deal_id": "4925153",
        "deal_path": str(ROOT / "deals" / "4925153.txt"),
        "source": "scratch",
        "phase": "find",
        "cost_ceiling": 300,
    }
    _write_control(campaign.directory, pipeline)
    code = run_pipeline(campaign, pipeline)
    assert code == 0
    assert calls["find"] == 2
    assert calls["widen"] == 1
    assert calls["isolated"] is True
    activity = "\n".join(campaign.campaign["activity"])
    assert "The stored frontier continues." in activity
    assert activity.index("The stored frontier continues.") < activity.index("Widening the game found from move 1")
    assert (campaign.directory / "verified" / "4925153_assisted_158.moves").is_file()
    assert not (ROOT / "solutions" / "4925153_assisted_158.moves").exists()
    assert "135" not in activity


def test_capped_widening_does_not_start_the_proof_search(tmp_path, monkeypatch):
    from spider.optimise_pipeline import run_pipeline

    def widen(campaign):
        return "capped"

    def prove(*args, **kwargs):
        raise AssertionError("a capped widener is not a finished route")

    monkeypatch.setattr("spider.unattended_optimiser.run_route_widener", widen)
    monkeypatch.setattr("spider.opening_search.run_opening_campaign", prove)
    campaign = _campaign(tmp_path, "capped")
    pipeline = {
        "deal_id": "4925153",
        "deal_path": str(ROOT / "deals" / "4925153.txt"),
        "source": "resume",
        "phase": "improve",
    }
    _write_control(campaign.directory, pipeline)
    assert run_pipeline(campaign, pipeline) == 0


def test_the_panel_does_not_import_the_finder():
    import spider.opening_search as opening_search
    import spider.play_optimise_panel as panel

    def modules(path: Path) -> list[str]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        return [
            node.module or ""
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        ]

    assert not any("opening_finder" in module for module in modules(Path(panel.__file__)))
    assert not any("opening_finder" in module for module in modules(Path(opening_search.__file__)))
    assert any(
        module.endswith("optimise_pipeline") for module in modules(Path(panel.__file__))
    )


def test_a_scratch_route_does_not_load_stored_games(tmp_path, monkeypatch):
    from spider.optimise_pipeline import install_isolated_route

    def stored_routes(*args, **kwargs):
        raise AssertionError("scratch must not load a stored route")

    def fake_auth(opening, path, **kwargs):
        return {
            "label": "found",
            "g": 180,
            "path_hash16": "abc123",
            "actions": [("deal",)],
            "foundations": 8,
        }

    monkeypatch.setattr("spider.packaged_runtime.load_optimiser_routes", stored_routes)
    monkeypatch.setattr("spider.incumbent_suffix.authenticate_moves_path", fake_auth)
    campaign = _campaign(tmp_path, "isolated")
    deal = tmp_path / "deal.txt"
    deal.write_text("marker\n", encoding="utf-8")
    moves = tmp_path / "found.moves"
    moves.write_text("# marker\n", encoding="utf-8")
    monkeypatch.setattr("spider.deal.load_deal", lambda path: ["marker"])
    from spider.engine import SpiderState

    monkeypatch.setattr(SpiderState, "from_cards", staticmethod(lambda cards: object()))
    install_isolated_route(campaign, moves, deal)
    assert campaign.campaign["incumbent_g"] == 180
    assert campaign.campaign["ceiling"] == 179
    assert campaign.campaign["best"]["source"] == "find"
    assert len(campaign.routes) == 1
    assert campaign.routes[0]["g"] == 180
    assert campaign.isolated is True
