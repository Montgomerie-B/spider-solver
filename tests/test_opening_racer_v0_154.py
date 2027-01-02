"""The opening race looks for any legal finish and does not prove it."""

from __future__ import annotations

import ast
import sys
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


def _two_moves():
    foundations = [_ka(suit) for suit in ("s", "h", "d", "c", "s", "h", "d")]
    left = _ka("c")
    return _columns(left[:9], left[9:11], left[11:], foundations=foundations, stock=[])


def test_racer_finishes_a_near_win_and_does_not_prove_it():
    from spider.opening_racer import race_from_opening

    before = SOLUTION_135.read_bytes()
    result = race_from_opening(
        _near_win(),
        time_limit_s=5.0,
        max_nodes=40,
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
    assert result["method"] == "race"
    assert result["search_ceiling_kind"] == "hard_path_cap"
    assert SOLUTION_135.read_bytes() == before


def test_racer_finishes_a_two_move_ending():
    from spider.opening_racer import race_from_opening

    result = race_from_opening(
        _two_moves(),
        time_limit_s=5.0,
        max_nodes=40,
        cost_ceiling=20,
    )
    assert result["solved"] is True
    assert result["solution_g"] == 2
    assert result["proof"] is False
    assert len(result["solution_actions"]) == 2


def test_a_zero_ceiling_does_not_take_the_paid_win():
    from spider.opening_racer import race_from_opening

    missed = race_from_opening(
        _near_win(),
        time_limit_s=2.0,
        max_nodes=30,
        cost_ceiling=0,
        replayed_cost=135,
    )
    assert missed["solved"] is False
    assert missed["proof"] is False
    assert missed["solution_actions"] == []
    assert missed["found_ceiling"] is None
    assert missed["proof_ceiling"] == 134
    assert missed["ceiling_kind"] == "replayed_incumbent"


def test_time_limit_zero_is_not_a_deadline_on_a_near_win():
    from spider.opening_racer import race_from_opening

    result = race_from_opening(
        _near_win(),
        time_limit_s=0.0,
        max_nodes=20,
        cost_ceiling=20,
    )
    assert result["solved"] is True
    assert result["solution_g"] == 1


def test_a_short_setup_comes_before_a_shuffle_or_a_deal():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    columns = [
        Column([card(2, "h")], [card(5, "c"), card(4, "s")]),
        Column([], [card(6, "c")]),
        Column([], [card(5, "h")]),
        Column([], [card(10, "s"), card(9, "s")]),
        Column([], [card(10, "s")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "d")]))
    state = SpiderState(columns, [card(2, "c")] * 10)
    options = _progress_options(state, 1)
    assert (0, 2, 1) in options
    assert ("deal",) not in options
    assert (3, 4, 1) not in options


def test_lengthening_the_longest_run_stays_available_beside_a_turn():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    columns = [
        Column([card(3, "d")], [card(6, "d")]),
        Column([], [card(7, "c")]),
        Column([], [card(10, "s"), card(9, "s")]),
        Column([], [card(8, "s")]),
        Column([], [card(10, "d")]),
        Column([], [card(9, "d")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "h")]))
    state = SpiderState(columns, [card(2, "c")] * 10)
    options = _progress_options(state, 1)
    assert (3, 2, 1) in options
    assert (0, 1, 1) in options
    assert (5, 4, 1) not in options
    assert ("deal",) not in options


def test_a_second_suit_stays_available_beside_a_turn():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    columns = [
        Column([card(3, "d")], [card(6, "d")]),
        Column([], [card(7, "c")]),
        Column([], [card(7, "s"), card(6, "s"), card(5, "s"), card(4, "s")]),
        Column([], [card(8, "h"), card(7, "h"), card(6, "h")]),
        Column([], [card(5, "h")]),
        Column([], [card(10, "d")]),
        Column([], [card(9, "d")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "c")]))
    state = SpiderState(columns, [])
    options = _progress_options(state, 1)
    assert (0, 1, 1) in options
    assert (4, 3, 1) in options
    assert (6, 5, 1) not in options


def test_a_same_suit_join_is_played_when_nothing_can_turn():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    columns = [
        Column([], [card(10, "s"), card(9, "s")]),
        Column([], [card(8, "h")]),
        Column([], [card(10, "d")]),
        Column([], [card(9, "d")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "c")]))
    state = SpiderState(columns, [card(2, "c")] * 10)
    options = _progress_options(state, 1)
    assert (3, 2, 1) in options
    assert ("deal",) not in options


def test_a_row_that_lands_on_nothing_is_not_dealt_while_a_move_remains():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _race_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    columns = [Column([], [card(6, "s")]), Column([], [card(5, "h")])]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "d")]))
    state = SpiderState(columns, [card(2, "c")] * 10)
    options = _race_options(state, 1)
    assert (1, 0, 1) in options
    assert ("deal",) not in options


def test_a_connecting_row_is_dealt_when_nothing_else_builds():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _race_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    columns = [Column([], [card(6, "s")])]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "d")]))
    stock = [card(5, "s")] + [card(13, "c")] * 9
    state = SpiderState(columns, stock)
    assert _race_options(state, 1) == [("deal",)]


def test_a_buried_king_is_freed_before_a_cosmetic_join():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    clubs = [card(rank, "c") for rank in range(12, 0, -1)]
    columns = [
        Column([], clubs),
        Column([card(13, "c")], [card(9, "d"), card(10, "h"), card(11, "s")]),
        Column([], [card(12, "d")]),
        Column([], [card(11, "c")]),
        Column([], [card(10, "s")]),
        Column([], [card(6, "d")]),
        Column([], [card(5, "d")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "h")]))
    state = SpiderState(columns, [])
    options = _progress_options(state, 1)
    assert (1, 2, 1) in options
    assert (6, 5, 1) not in options


def test_a_foreign_card_is_lifted_off_a_built_run():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    spades = [card(rank, "s") for rank in range(7, 1, -1)]
    columns = [
        Column([], spades + [card(9, "d")]),
        Column([], [card(10, "h")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "c")]))
    state = SpiderState(columns, [])
    options = _progress_options(state, 1)
    assert (0, 1, 1) in options


def test_a_peel_that_cannot_continue_does_not_block_the_deal():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _race_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    spades = [card(rank, "s") for rank in range(7, 1, -1)]
    columns = [
        Column([], [card(8, "s"), card(2, "c"), card(1, "c")]),
        Column([], [card(8, "d")] + spades),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "h")]))
    stock = [card(8, "s")] + [card(3, "d")] * 9
    state = SpiderState(columns, stock)
    assert _race_options(state, 1) == [("deal",)]


def test_a_shorter_pile_does_not_take_the_home_of_a_buried_long_run():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    spades = [card(rank, "s") for rank in range(12, 1, -1)]
    diamonds = [card(rank, "d") for rank in range(13, 5, -1)]
    columns = [
        Column([], spades + [card(7, "s")]),
        Column([], [card(8, "h"), card(1, "h")]),
        Column([], [card(2, "h")]),
        Column([], diamonds + [card(1, "s")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "c")]))
    state = SpiderState(columns, [])
    assert _progress_options(state, 1) == [(1, 2, 1)]


def test_a_covered_home_is_cleared_before_a_shorter_join():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    spades = [card(rank, "s") for rank in range(12, 1, -1)]
    diamonds = [card(rank, "d") for rank in range(13, 5, -1)]
    columns = [
        Column([], spades + [card(7, "s")]),
        Column([], [card(8, "h"), card(1, "h")]),
        Column([], [card(2, "h"), card(10, "d")]),
        Column([], [card(11, "d")]),
        Column([], diamonds + [card(1, "s")]),
        Column([], [card(5, "d")]),
        Column([], [card(4, "d")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "c")]))
    state = SpiderState(columns, [])
    assert _progress_options(state, 1) == [(2, 3, 1)]


def test_an_ace_run_uncovers_the_next_higher_card_not_the_king():
    from spider.cards import Card
    from spider.engine import Column, SpiderState
    from spider.opening_racer import _progress_options

    def card(rank: int, suit: str) -> Card:
        return Card(suit, rank)

    spades = [card(rank, "s") for rank in range(11, 0, -1)]
    columns = [
        Column([], spades),
        Column([], [card(12, "s"), card(7, "d")]),
        Column([], [card(8, "c")]),
        Column([], [card(5, "h")]),
        Column([], [card(4, "d")]),
    ]
    while len(columns) < 10:
        columns.append(Column([], [card(13, "h")]))
    state = SpiderState(columns, [])
    options = _progress_options(state, 1)
    assert options == [(1, 2, 1)]


def test_racer_source_does_not_read_a_stored_game_or_the_remainder():
    import spider.opening_racer as racer
    import spider.opening_search as opening_search
    import spider.play_optimise_panel as panel

    source = Path(racer.__file__).read_text(encoding="utf-8")
    assert "admissible_remaining" not in source
    assert "replayed_incumbent_cost" not in source
    assert "4925153_assisted_135" not in source

    def modules(path: Path) -> list[str]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        return [
            node.module or ""
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        ]

    assert not any("opening_racer" in module for module in modules(Path(panel.__file__)))
    assert not any("opening_racer" in module for module in modules(Path(opening_search.__file__)))
    assert not any(
        "reveal_aware" in module or "purposeful_macro" in module or "planner" in module
        for module in modules(Path(racer.__file__))
    )
