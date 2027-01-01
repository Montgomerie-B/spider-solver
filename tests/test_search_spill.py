"""A spilled frontier continues the same search past the RAM copy."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spider.research_actions import all_legal_actions, opening_from_deal
from spider.packed_state import pack_state, unpack_state
from spider.search_kernel import SearchLimits, run_search
from spider.search_spill import FrontierSpill

DEAL = ROOT / "deals" / "4925153.txt"


def _run(path, unique, *, fraction, heap_page=8192, diagnostics=None):
    opening = opening_from_deal(DEAL)
    return run_search(
        [{"g": 0, "ordered_digest": pack_state(opening).hex()}],
        limits=SearchLimits(
            max_unique=unique,
            time_limit_s=30,
            rss_abort_mb=8192,
            cost_ceiling=300,
            spill_dir=None if path is None else str(path),
            spill_rss_fraction=fraction,
            heap_page=heap_page,
        ),
        identity_fn=pack_state,
        store_fn=pack_state,
        unpack_fn=unpack_state,
        lane_names=("cost",),
        lane_key_fns=[lambda _state, g: (int(g),)],
        actions_fn=all_legal_actions,
        is_terminal=lambda _state: False,
        representation="compact",
        diagnostics=diagnostics,
    )


def _signature(result):
    rows = [
        (int(node.parent), int(node.g), None if node.action is None else tuple(node.action))
        for node in result.nodes
    ]
    return sorted(
        rows,
        key=lambda row: (
            row[0],
            row[1],
            "" if row[2] is None else ",".join(str(part) for part in row[2]),
        ),
    )


def test_a_spilled_search_follows_the_live_working_set(tmp_path, monkeypatch):
    monkeypatch.setattr("spider.search_kernel.rss_mb", lambda: 9000.0)
    monkeypatch.setattr("spider.search_kernel.working_set_mb", lambda: 10.0)
    result = _run(tmp_path / "frontier.sqlite", 12, fraction=0.0)
    assert result.stop_reason == "unique limit"
    assert result.unique == 12


def test_spilled_search_matches_memory_and_resumes(tmp_path):
    memory = _run(None, 8, fraction=0.72)
    assert memory.stop_reason == "unique limit"
    assert memory.unique == 8
    spilled_path = tmp_path / "frontier.sqlite"
    spilled = _run(spilled_path, 8, fraction=0.0)
    assert spilled.stop_reason == "unique limit"
    assert spilled.unique == 8
    assert _signature(spilled) == _signature(memory)
    stored = FrontierSpill.peek(spilled_path)
    assert stored["resumable"] is True
    assert stored["unique"] == 8
    del spilled
    resumed = _run(spilled_path, 14, fraction=0.0)
    assert resumed.unique > 8
    assert resumed.stop_reason == "unique limit"
    assert resumed.unique == 14


def test_a_paged_heap_matches_memory_and_stays_small(tmp_path):
    memory = _run(None, 12, fraction=0.72)
    diagnostics = {}
    spilled = _run(
        tmp_path / "paged.sqlite",
        12,
        fraction=0.0,
        heap_page=3,
        diagnostics=diagnostics,
    )
    assert spilled.stop_reason == "unique limit"
    assert _signature(spilled) == _signature(memory)
    heap = diagnostics["heaps"]["cost"]
    assert heap.__class__.__name__ == "PagedHeap"
    assert len(heap.resident) <= 6
    assert len(heap) > 6


def test_a_resumed_spill_expands_past_the_hot_memory_sample(tmp_path, monkeypatch):
    sample = {"mb": 10.0}
    monkeypatch.setattr("spider.search_kernel.rss_mb", lambda: 9000.0)
    monkeypatch.setattr("spider.search_kernel.working_set_mb", lambda: sample["mb"])
    path = tmp_path / "frontier.sqlite"
    first = _run(path, 6, fraction=0.0, heap_page=4)
    assert first.stop_reason == "unique limit"
    assert first.unique == 6
    spill = FrontierSpill(path)
    spill._set_meta("expanded", "2048")
    spill.con.commit()
    spill.close()
    sample["mb"] = 9000.0
    resumed = _run(path, 12, fraction=0.0, heap_page=4)
    assert resumed.stop_reason == "unique limit"
    assert resumed.unique == 12


def test_paged_heap_pop_order_matches_heapq(tmp_path):
    import heapq
    import random

    from spider.search_spill import PagedHeap

    spill = FrontierSpill(tmp_path / "order.sqlite")
    rng = random.Random(1)
    live = []
    paged = PagedHeap(spill, "cost", 1, disk=0)
    for step in range(300):
        if rng.random() < 0.65 or not live:
            item = (rng.randint(-4, 4), rng.randint(-2, 2), step)
            heapq.heappush(live, item)
            paged.push(item)
        else:
            assert paged.pop() == heapq.heappop(live)
        assert len(paged.resident) <= 2
    rest = []
    while live:
        rest.append(heapq.heappop(live))
    paged.store_resident()
    spill.con.commit()
    reopened = PagedHeap.open(spill, "cost", 1)
    assert [reopened.pop() for _ in rest] == rest
    spill.close()


def test_an_old_json_heap_blob_is_paged_before_it_is_popped(tmp_path):
    import json

    path = tmp_path / "old.sqlite"
    spill = FrontierSpill(path)
    items = [(k % 5 - 2, 1000 - k, k) for k in range(500)]
    spill.con.execute(
        "INSERT INTO blobs(k, v) VALUES (?, ?)",
        ("heap:cost", b"J" + json.dumps(items).encode("ascii")),
    )
    spill.con.commit()
    heaps, _entry = spill.load_heaps(["cost"], page=4)
    heap = heaps["cost"]
    assert len(heap.resident) <= 8
    assert spill._meta("heap_store") == "paged"
    assert [heap.pop() for _ in items] == sorted(items)
    spill.close()


def test_an_old_integer_heap_blob_keeps_numeric_order(tmp_path):
    path = tmp_path / "ints.sqlite"
    spill = FrontierSpill(path)
    items = [5, 1, 2**80 + 3, 0, 9, 2**70]
    raw = b"".join(int(item).to_bytes(16, "little", signed=False) for item in items)
    spill.con.execute(
        "INSERT INTO blobs(k, v) VALUES (?, ?)",
        ("heap:cost", b"I" + raw),
    )
    spill.con.commit()
    heaps, _entry = spill.load_heaps(["cost"], page=2)
    heap = heaps["cost"]
    assert len(heap.resident) <= 4
    assert [heap.pop() for _ in items] == sorted(items)
    spill.close()
