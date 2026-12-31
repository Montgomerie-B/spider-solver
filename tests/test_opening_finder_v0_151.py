"""The from-move-1 finder stops at the first win and does not prove it."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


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


def test_finder_stops_at_the_first_win_and_does_not_prove_it():
    from spider.opening_finder import find_from_opening

    result = find_from_opening(
        _near_win(),
        time_limit_s=5.0,
        max_unique=40,
        rss_abort_mb=1024,
        cost_ceiling=20,
    )
    assert result["stop_reason"] == "solved"
    assert result["solved"] is True
    assert result["replay_ok"] is True
    assert result["solution_g"] == 1
    assert result["proof"] is False
    assert result["found_ceiling"] == 0
    assert result["proof_ceiling"] == 0
    assert result["ceiling_kind"] == "found_game"
    assert result["replayed_cost"] is None
    assert result["search_ceiling_kind"] == "hard_path_cap"


def test_a_replayed_game_stays_a_tighter_ceiling_than_a_worse_find():
    from spider.opening_finder import ceiling_after_found_game, find_from_opening
    from spider.opening_search import replayed_incumbent_cost

    assert replayed_incumbent_cost("4925153") == 135
    assert ceiling_after_found_game(158, 135) == 134
    assert ceiling_after_found_game(135, 135) == 134
    assert ceiling_after_found_game(120, 135) == 119
    assert ceiling_after_found_game(158, None) == 157
    result = find_from_opening(
        _near_win(),
        time_limit_s=5.0,
        max_unique=40,
        rss_abort_mb=1024,
        replayed_cost=135,
    )
    assert result["solution_g"] == 1
    assert result["found_ceiling"] == 0
    assert result["proof_ceiling"] == 0
    assert result["ceiling_kind"] == "found_game"
    assert result["proof"] is False
    missed = find_from_opening(
        _near_win(),
        time_limit_s=0.0,
        max_unique=1,
        rss_abort_mb=1024,
        cost_ceiling=0,
        replayed_cost=135,
    )
    assert missed["solved"] is False
    assert missed["proof"] is False
    assert missed["found_ceiling"] is None
    assert missed["proof_ceiling"] == 134
    assert missed["ceiling_kind"] == "replayed_incumbent"


def test_finder_is_not_the_play_lab_or_proof_entry():
    import spider.opening_finder as finder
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
    finder_modules = modules(Path(finder.__file__))
    assert any(module.endswith("global_search_experiment") for module in finder_modules)
    assert not any(
        "reveal_aware" in module or "purposeful_macro" in module
        for module in finder_modules
    )
