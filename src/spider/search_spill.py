"""Disk copy of a best-first frontier.

The search rules stay in the kernel. This store keeps identities, nodes, and
the open heaps so a search can continue after RAM fills. After the frontier
spills, each lane holds only a page of heap entries in RAM. A snapshot is
resumable only when the heaps and the nodes were committed together. An
unfinished transaction rolls back to that snapshot.
"""

from __future__ import annotations

import array
import heapq
import json
import sqlite3
from collections import OrderedDict
from pathlib import Path
from typing import Optional


_MISSING = object()
_HOT_LIMIT = 20_000
_HEAP_PAGE = 8192
_INSERT_BATCH = 2000


def _encode_action(action) -> Optional[str]:
    if action is None:
        return None
    return json.dumps(list(action))


def _decode_action(raw: Optional[str]):
    if raw is None:
        return None
    return tuple(json.loads(raw))


def _dump_solution(result) -> bytes:
    payload = {
        "incumbent_g": result.incumbent_g,
        "terminals": [
            {
                "node": int(item["node"]),
                "g": int(item["g"]),
                "origin": int(item["origin"]),
                "ident": item["ident"],
                "store": item["store"],
                "action": None if item.get("action") is None else list(item["action"]),
            }
            for item in result.terminals
        ],
    }
    return json.dumps(payload).encode("utf-8")


def _keep_hot(hot: OrderedDict, limit: int) -> None:
    extra = len(hot) - int(limit)
    for _ in range(max(0, extra)):
        hot.popitem(last=False)


def _dump_heap(items: list) -> bytes:
    if not items:
        return b"I"
    if isinstance(items[0], int):
        try:
            raw = bytearray()
            for item in items:
                raw += int(item).to_bytes(16, "little", signed=False)
            return b"I" + bytes(raw)
        except OverflowError:
            pass
    return b"J" + json.dumps(items).encode("utf-8")


def _load_heap(blob: bytes) -> list:
    if not blob or blob == b"I":
        return []
    kind = blob[:1]
    body = blob[1:]
    if kind == b"I":
        return [int.from_bytes(body[i:i + 16], "little", signed=False) for i in range(0, len(body), 16)]
    loaded = json.loads(body.decode("utf-8"))
    restored = []
    for item in loaded:
        restored.append(tuple(item) if isinstance(item, list) else item)
    return restored


def _encode_order_int(value: int) -> bytes:
    if value < -(1 << 63) or value >= (1 << 63):
        raise OverflowError(value)
    raw = int(value).to_bytes(8, "big", signed=True)
    return bytes((raw[0] ^ 0x80,)) + raw[1:]


def _decode_order_int(raw: bytes) -> int:
    flipped = bytes((raw[0] ^ 0x80,)) + raw[1:]
    return int.from_bytes(flipped, "big", signed=True)


def encode_item(item) -> tuple:
    """Order-preserving bytes. Smaller items sort first, as in the heap."""

    if isinstance(item, int):
        if item < 0 or item >= (1 << 128):
            raise OverflowError(item)
        return "I", int(item).to_bytes(16, "big", signed=False)
    if isinstance(item, tuple):
        return "T", b"".join(_encode_order_int(int(part)) for part in item)
    raise TypeError(f"heap entry {type(item)!r} is not a key")


def decode_item(kind: str, raw: bytes):
    if kind == "I":
        return int.from_bytes(raw, "big", signed=False)
    if kind == "T":
        if len(raw) % 8 != 0:
            raise ValueError("short heap key")
        return tuple(_decode_order_int(raw[i:i + 8]) for i in range(0, len(raw), 8))
    raise ValueError(f"unknown heap entry {kind!r}")


def _take_int_items(buf: bytes, final: bool) -> tuple:
    count = len(buf) // 16
    items = [
        int.from_bytes(buf[i * 16:(i + 1) * 16], "little", signed=False)
        for i in range(count)
    ]
    rest = buf[count * 16:]
    if final and rest:
        raise RuntimeError("stored heap ended inside an integer")
    return items, rest


def _take_json_tuples(buf: bytes, final: bool) -> tuple:
    """Pull complete integer tuples out of a ``json.dumps`` heap blob."""

    text = buf.decode("ascii")
    decoder = json.JSONDecoder()
    items = []
    index = 0
    size = len(text)
    while index < size:
        while index < size and text[index] in " \t\r\n,":
            index += 1
        if index >= size:
            break
        if text[index] == "[":
            nxt = index + 1
            while nxt < size and text[nxt] in " \t\r\n":
                nxt += 1
            if nxt >= size:
                break
            if text[nxt] == "[":
                index += 1
                continue
            if text[nxt] == "]":
                index = nxt + 1
                continue
        if text[index] == "]":
            index += 1
            continue
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            break
        if not isinstance(value, list) or any(isinstance(part, (list, dict, str)) for part in value):
            raise RuntimeError("stored heap entry is not an integer tuple")
        items.append(tuple(int(part) for part in value))
        index = end
    rest = text[index:].encode("ascii")
    if final and rest.strip(b" \t\r\n[]"):
        raise RuntimeError("stored heap ended inside an entry")
    return items, rest


class FrontierSpill:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(self.path), timeout=60)
        self.con.isolation_level = "DEFERRED"
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=NORMAL")
        # Keep the page cache small so a spilled frontier is not also resident.
        self.con.execute("PRAGMA cache_size=-16384")
        self.con.execute("PRAGMA mmap_size=0")
        self._schema()
        self.hot_nodes: OrderedDict = OrderedDict()
        self.hot_best: OrderedDict = OrderedDict()
        self.hot_expand: OrderedDict = OrderedDict()
        self.hot_pruned: set = set()
        self.hot_limit = _HOT_LIMIT
        self.checkpoint_expanded = -50_000
        self.active = False
        self.resumable = self._meta("resumable") == "1"
        if self.resumable:
            self.node_count = int(self.con.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
            self.unique = int(self.con.execute("SELECT COUNT(*) FROM best").fetchone()[0])
            self.active = self.node_count > 0
            self.resumable = self.active
        else:
            self.node_count = 0
            self.unique = 0

    def close(self) -> None:
        self.con.close()

    def _schema(self) -> None:
        self.con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
        self.con.execute("CREATE TABLE IF NOT EXISTS best (ident BLOB PRIMARY KEY, g INTEGER)")
        self.con.execute("CREATE TABLE IF NOT EXISTS expanded (ident BLOB PRIMARY KEY, g INTEGER)")
        self.con.execute(
            "CREATE TABLE IF NOT EXISTS nodes ("
            "id INTEGER PRIMARY KEY, ident BLOB, store BLOB, g INTEGER, "
            "origin INTEGER, parent INTEGER, action TEXT, depth INTEGER)"
        )
        self.con.execute("CREATE TABLE IF NOT EXISTS pruned (ident BLOB PRIMARY KEY)")
        self.con.execute("CREATE TABLE IF NOT EXISTS blobs (k TEXT PRIMARY KEY, v BLOB)")
        self.con.execute(
            "CREATE TABLE IF NOT EXISTS heap_entry ("
            "lane TEXT NOT NULL, ord BLOB NOT NULL, kind TEXT NOT NULL)"
        )
        self.con.execute(
            "CREATE INDEX IF NOT EXISTS heap_entry_order ON heap_entry(lane, ord)"
        )
        self.con.commit()

    def _meta(self, key: str) -> Optional[str]:
        row = self.con.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return None if row is None else str(row[0])

    def _set_meta(self, key: str, value) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO meta(k, v) VALUES (?, ?)",
            (key, str(value)),
        )

    @classmethod
    def peek(cls, path) -> Optional[dict]:
        candidate = Path(path)
        if not candidate.is_file():
            return None
        con = sqlite3.connect(str(candidate), timeout=30)
        try:
            row = con.execute(
                "SELECT v FROM meta WHERE k='resumable'"
            ).fetchone()
            if row is None or str(row[0]) != "1":
                return {"resumable": False}
            unique = con.execute("SELECT COUNT(*) FROM best").fetchone()
            store = con.execute(
                "SELECT v FROM meta WHERE k='heap_store'"
            ).fetchone()
            return {
                "resumable": True,
                "unique": int(unique[0]),
                "paged": store is not None and str(store[0]) == "paged",
            }
        except sqlite3.Error:
            return {"resumable": False}
        finally:
            con.close()

    def activate(self, best_g: dict, nodes: list, seen_expand: dict, pruned: set) -> tuple:
        """Copy a RAM frontier into this file and return the disk views.

        The caller drops the RAM objects after this returns. The heaps are
        checkpointed by the kernel once those views are installed.
        """

        if self.resumable:
            raise RuntimeError("a stored frontier is not replaced")
        self.con.execute("DELETE FROM best")
        self.con.execute("DELETE FROM expanded")
        self.con.execute("DELETE FROM nodes")
        self.con.execute("DELETE FROM pruned")
        self.con.execute("DELETE FROM heap_entry")
        self.con.executemany("INSERT INTO best(ident, g) VALUES (?, ?)", best_g.items())
        self.con.executemany(
            "INSERT INTO expanded(ident, g) VALUES (?, ?)",
            seen_expand.items(),
        )
        self.con.executemany(
            "INSERT INTO nodes(id, ident, store, g, origin, parent, action, depth) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (
                    index,
                    node.ident,
                    node.store,
                    int(node.g),
                    int(node.origin),
                    int(node.parent),
                    _encode_action(node.action),
                    int(node.depth),
                )
                for index, node in enumerate(nodes)
            ),
        )
        if pruned:
            self.con.executemany("INSERT INTO pruned(ident) VALUES (?)", ((item,) for item in pruned))
        self.node_count = len(nodes)
        self.unique = len(best_g)
        self.active = True
        self.hot_nodes.clear()
        self.hot_best.clear()
        self.hot_expand.clear()
        self.hot_pruned.clear()
        return self.best_view(), self.node_view(), self.expand_view(), self.pruned_view()

    def page_heaps(self, heaps: dict, page: int) -> None:
        """Move in-memory lane heaps into the spill file, one lane at a time."""

        import gc

        from spider.research_actions import release_unused_working_set

        page = max(1, int(page))
        for name, heap in list(heaps.items()):
            if isinstance(heap, PagedHeap):
                heap.page = page
                continue
            held = heap
            paged = PagedHeap(self, name, page, disk=0)
            heaps[name] = paged
            paged.disk = self._ingest(name, held)
            if paged.disk:
                paged._refresh_disk_min()
            self._set_meta(f"heap_n:{name}", int(paged.disk))
            del held
            gc.collect()
            release_unused_working_set()
        self._set_meta("heap_store", "paged")

    def _insert_rows(self, rows) -> None:
        self.con.executemany(
            "INSERT INTO heap_entry(lane, ord, kind) VALUES (?, ?, ?)",
            rows,
        )

    def _ingest(self, lane: str, items) -> int:
        batch = []
        total = 0
        for item in items:
            kind, raw = encode_item(item)
            batch.append((lane, raw, kind))
            if len(batch) >= _INSERT_BATCH:
                self._insert_rows(batch)
                total += len(batch)
                batch.clear()
                self.con.commit()
        if batch:
            self._insert_rows(batch)
            total += len(batch)
            self.con.commit()
        self._set_meta(f"heap_n:{lane}", total)
        return total

    def _migrate_blobs(self, names) -> None:
        """Stream an older whole-heap blob into pages. The blob is not loaded whole."""

        for name in names:
            row = self.con.execute(
                "SELECT rowid FROM blobs WHERE k=?",
                (f"heap:{name}",),
            ).fetchone()
            if row is None:
                continue
            self.con.execute("DELETE FROM heap_entry WHERE lane=?", (name,))
            self.con.commit()
            total = self._stream_blob(name, int(row[0]))
            self.con.execute("DELETE FROM blobs WHERE k=?", (f"heap:{name}",))
            self._set_meta(f"heap_n:{name}", total)
            self.con.commit()

    def _stream_blob(self, lane: str, rowid: int) -> int:
        position = 0
        buf = b""
        kind = b""
        total = 0
        while True:
            blob = self.con.blobopen("blobs", "v", rowid, readonly=True)
            try:
                blob.seek(position)
                part = blob.read(1024 * 1024)
            finally:
                blob.close()
            if not part:
                if buf:
                    items, buf = self._parse_blob_chunk(kind, buf, final=True)
                    if items:
                        total += self._ingest(lane, items)
                break
            if not kind:
                kind = part[:1]
                part = part[1:]
                position += 1
                if kind not in (b"I", b"J"):
                    raise RuntimeError("stored heap has an unknown encoding")
            position += len(part)
            buf += part
            items, buf = self._parse_blob_chunk(kind, buf, final=False)
            if items:
                total += self._ingest(lane, items)
                buf = buf if isinstance(buf, bytes) else bytes(buf)
        if buf.strip(b" \t\r\n[]"):
            raise RuntimeError("stored heap ended inside an entry")
        return total

    @staticmethod
    def _parse_blob_chunk(kind: bytes, buf: bytes, final: bool) -> tuple:
        if kind == b"I":
            return _take_int_items(buf, final)
        return _take_json_tuples(buf, final)

    def best_view(self):
        return _DiskMap(self, "best", self.hot_best)

    def expand_view(self):
        return _DiskMap(self, "expanded", self.hot_expand)

    def node_view(self):
        return _DiskNodes(self)

    def pruned_view(self):
        return _DiskSet(self)

    def due(self, expanded: int) -> bool:
        return int(expanded) - int(self.checkpoint_expanded) >= 50_000

    def shrink(self) -> None:
        self.hot_nodes.clear()
        self.hot_best.clear()
        self.hot_expand.clear()
        self.hot_pruned.clear()

    def insert_node(self, index: int, node) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO nodes(id, ident, store, g, origin, parent, action, depth) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(index),
                node.ident,
                node.store,
                int(node.g),
                int(node.origin),
                int(node.parent),
                _encode_action(node.action),
                int(node.depth),
            ),
        )

    def fetch_node(self, index: int):
        row = self.con.execute(
            "SELECT ident, store, g, origin, parent, action, depth FROM nodes WHERE id=?",
            (int(index),),
        ).fetchone()
        if row is None:
            raise IndexError(index)
        from spider.search_kernel import CompactSearchNode

        return CompactSearchNode(
            row[0],
            row[1],
            int(row[2]),
            int(row[3]),
            int(row[4]),
            _decode_action(row[5]),
            int(row[6]),
        )

    def note_new_identity(self) -> None:
        self.unique += 1

    def checkpoint(self, heaps: dict, entry_nodes, result) -> None:
        for name, heap in list(heaps.items()):
            if not isinstance(heap, PagedHeap):
                held = heap
                paged = PagedHeap(self, name, _HEAP_PAGE, disk=0)
                heaps[name] = paged
                paged.disk = self._ingest(name, held)
                if paged.disk:
                    paged._refresh_disk_min()
                del held
                heap = paged
            heap.store_resident()
            self.con.execute("DELETE FROM blobs WHERE k=?", (f"heap:{name}",))
        self._set_meta("heap_store", "paged")
        blob = b"" if entry_nodes is None else entry_nodes.tobytes()
        self.con.execute(
            "INSERT OR REPLACE INTO blobs(k, v) VALUES (?, ?)",
            ("entry_nodes", blob),
        )
        self._set_meta("unique", int(result.unique))
        self._set_meta("expanded", int(result.expanded))
        self._set_meta("generated", int(result.generated))
        self._set_meta("duplicate_skips", int(result.duplicate_skips))
        self._set_meta("stale_skips", int(result.stale_skips))
        self._set_meta("lower_bound_prunes", int(result.lower_bound_prunes))
        self._set_meta("proof_prune_identities", int(result.proof_prune_identities))
        self._set_meta("node_count", int(self.node_count))
        self._set_meta("resumable", "1")
        self.con.execute(
            "INSERT OR REPLACE INTO blobs(k, v) VALUES (?, ?)",
            ("solution", _dump_solution(result)),
        )
        self.con.commit()
        self.resumable = True
        self.checkpoint_expanded = int(result.expanded)

    def load_heaps(self, names, page: int = _HEAP_PAGE) -> tuple:
        page = max(1, int(page))
        if self._meta("heap_store") != "paged":
            self._migrate_blobs(names)
            self._set_meta("heap_store", "paged")
            self.con.commit()
        heaps = {name: PagedHeap.open(self, name, page) for name in names}
        row = self.con.execute("SELECT v FROM blobs WHERE k='entry_nodes'").fetchone()
        entry = array.array("I")
        if row and row[0]:
            entry.frombytes(bytes(row[0]))
        return heaps, entry

    def load_counters(self) -> dict:
        keys = (
            "unique",
            "expanded",
            "generated",
            "duplicate_skips",
            "stale_skips",
            "lower_bound_prunes",
            "proof_prune_identities",
        )
        return {key: int(self._meta(key) or 0) for key in keys}

    def load_solution(self) -> dict:
        row = self.con.execute("SELECT v FROM blobs WHERE k='solution'").fetchone()
        if not row or not row[0]:
            return {"incumbent_g": None, "terminals": []}
        payload = json.loads(bytes(row[0]).decode("utf-8"))
        terminals = []
        for item in payload.get("terminals") or []:
            action = item.get("action")
            terminals.append(
                {
                    "node": int(item["node"]),
                    "g": int(item["g"]),
                    "origin": int(item["origin"]),
                    "ident": str(item["ident"]),
                    "store": str(item["store"]),
                    "action": None if action is None else tuple(action),
                }
            )
        incumbent = payload.get("incumbent_g")
        return {
            "incumbent_g": None if incumbent is None else int(incumbent),
            "terminals": terminals,
        }


class _DiskMap:
    def __init__(self, spill: FrontierSpill, table: str, hot: dict):
        self.spill = spill
        self.table = table
        self.hot = hot

    def get(self, key, default=None):
        if key in self.hot:
            self.hot.move_to_end(key)
            return self.hot[key]
        row = self.spill.con.execute(
            f"SELECT g FROM {self.table} WHERE ident=?",
            (key,),
        ).fetchone()
        if row is None:
            return default
        value = int(row[0])
        self.hot[key] = value
        self.hot.move_to_end(key)
        self._trim()
        return value

    def __contains__(self, key) -> bool:
        return self.get(key, _MISSING) is not _MISSING

    def __getitem__(self, key):
        value = self.get(key, _MISSING)
        if value is _MISSING:
            raise KeyError(key)
        return value

    def __setitem__(self, key, value) -> None:
        new = key not in self
        self.hot[key] = int(value)
        self.hot.move_to_end(key)
        self.spill.con.execute(
            f"INSERT OR REPLACE INTO {self.table}(ident, g) VALUES (?, ?)",
            (key, int(value)),
        )
        if new and self.table == "best":
            self.spill.note_new_identity()
        self._trim()

    def __len__(self) -> int:
        if self.table == "best":
            return int(self.spill.unique)
        row = self.spill.con.execute(f"SELECT COUNT(*) FROM {self.table}").fetchone()
        return int(row[0])

    def _trim(self) -> None:
        _keep_hot(self.hot, self.spill.hot_limit)


class _DiskNodes:
    def __init__(self, spill: FrontierSpill):
        self.spill = spill

    def __len__(self) -> int:
        return int(self.spill.node_count)

    def _remember(self, index: int, node) -> None:
        hot = self.spill.hot_nodes
        hot[index] = node
        hot.move_to_end(index)
        _keep_hot(hot, self.spill.hot_limit)

    def append(self, node) -> None:
        index = int(self.spill.node_count)
        self.spill.insert_node(index, node)
        self.spill.node_count += 1
        self._remember(index, node)

    def __getitem__(self, index: int):
        index = int(index)
        held = self.spill.hot_nodes.get(index)
        if held is not None:
            self.spill.hot_nodes.move_to_end(index)
            return held
        node = self.spill.fetch_node(index)
        self._remember(index, node)
        return node

    def __iter__(self):
        for index in range(len(self)):
            yield self[index]

    def __setitem__(self, index: int, node) -> None:
        index = int(index)
        self.spill.insert_node(index, node)
        self.spill.hot_nodes[index] = node


class _DiskSet:
    def __init__(self, spill: FrontierSpill):
        self.spill = spill

    def add(self, key) -> None:
        if key in self:
            return
        self.spill.hot_pruned.add(key)
        self.spill.con.execute("INSERT OR IGNORE INTO pruned(ident) VALUES (?)", (key,))

    def __contains__(self, key) -> bool:
        if key in self.spill.hot_pruned:
            return True
        row = self.spill.con.execute(
            "SELECT 1 FROM pruned WHERE ident=?",
            (key,),
        ).fetchone()
        if row is None:
            return False
        self.spill.hot_pruned.add(key)
        return True

    def __iter__(self):
        yielded = set()
        for key in self.spill.hot_pruned:
            yielded.add(key)
            yield key
        for (key,) in self.spill.con.execute("SELECT ident FROM pruned"):
            if key not in yielded:
                yield key


class PagedHeap:
    """Best-first lane heap with a bounded resident page and the rest on disk."""

    def __init__(self, spill: FrontierSpill, lane: str, page: int, disk: int = 0):
        self.spill = spill
        self.lane = lane
        self.page = max(1, int(page))
        self.resident: list = []
        self.disk = int(disk)
        self._disk_min = None

    @classmethod
    def open(cls, spill: FrontierSpill, lane: str, page: int) -> "PagedHeap":
        saved = spill._meta(f"heap_n:{lane}")
        if saved is None:
            count = spill.con.execute(
                "SELECT COUNT(*) FROM heap_entry WHERE lane=?",
                (lane,),
            ).fetchone()
            disk = int(count[0])
        else:
            disk = int(saved)
        heap = cls(spill, lane, page, disk)
        if disk:
            heap._refresh_disk_min()
        return heap

    def push(self, item) -> None:
        heapq.heappush(self.resident, item)
        if len(self.resident) >= self.page * 2:
            self._evict()

    def pop(self):
        self._fill()
        if not self.resident:
            raise IndexError("pop from an empty heap")
        return heapq.heappop(self.resident)

    def __len__(self) -> int:
        return len(self.resident) + int(self.disk)

    def __bool__(self) -> bool:
        return bool(self.resident) or self.disk > 0

    def __getitem__(self, index: int):
        if index != 0:
            raise IndexError(index)
        self._fill()
        if not self.resident:
            raise IndexError("empty heap")
        return self.resident[0]

    def store_resident(self) -> None:
        if self.resident:
            self._write(list(self.resident))
            self.resident = []
        self.spill._set_meta(f"heap_n:{self.lane}", int(self.disk))

    def _evict(self) -> None:
        items = self.resident
        items.sort()
        keep = items[: self.page]
        rest = items[self.page :]
        self.resident = keep
        heapq.heapify(self.resident)
        self._write(rest)

    def _fill(self) -> None:
        if self.disk <= 0:
            return
        if self._disk_min is None:
            self._refresh_disk_min()
        if self.disk <= 0 or self._disk_min is None:
            return
        if self.resident and encode_item(self.resident[0])[1] <= self._disk_min:
            return
        pulled = self._take(self.page)
        merged = list(self.resident) + pulled
        merged.sort()
        if len(merged) > self.page:
            self._write(merged[self.page :])
            merged = merged[: self.page]
        self.resident = merged
        heapq.heapify(self.resident)

    def _refresh_disk_min(self) -> None:
        row = self.spill.con.execute(
            "SELECT ord FROM heap_entry WHERE lane=? ORDER BY ord LIMIT 1",
            (self.lane,),
        ).fetchone()
        if row is None:
            self.disk = 0
            self._disk_min = None
            return
        self._disk_min = bytes(row[0])

    def _take(self, limit: int) -> list:
        rows = self.spill.con.execute(
            "SELECT rowid, ord, kind FROM heap_entry WHERE lane=? ORDER BY ord, rowid LIMIT ?",
            (self.lane, int(limit)),
        ).fetchall()
        if not rows:
            self.disk = 0
            self._disk_min = None
            return []
        self.spill.con.executemany(
            "DELETE FROM heap_entry WHERE rowid=?",
            ((int(row[0]),) for row in rows),
        )
        self.disk -= len(rows)
        items = [decode_item(str(row[2]), bytes(row[1])) for row in rows]
        self._refresh_disk_min()
        return items

    def _write(self, items) -> None:
        if not items:
            return
        rows = []
        smallest = self._disk_min
        for item in items:
            kind, raw = encode_item(item)
            rows.append((self.lane, raw, kind))
            if smallest is None or raw < smallest:
                smallest = raw
        self._insert(rows)
        self.disk += len(rows)
        self._disk_min = smallest

    def _insert(self, rows) -> None:
        self.spill.con.executemany(
            "INSERT INTO heap_entry(lane, ord, kind) VALUES (?, ?, ?)",
            rows,
        )
