"""Word-level search over entity names, synonyms and definitions: exact identifier, exact name, synonym, BM25."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

_TOKEN = re.compile(r"[a-z0-9]+")
_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.]*:[A-Za-z0-9_.-]+$")
K1, B = 1.2, 0.75


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class LexicalIndex:
    """`entities`: dicts with id, type, name and optional synonyms, definition, symbol."""

    def __init__(self, entities: list[dict]):
        self.by_id = {e["id"]: e for e in entities}
        self.upper = {i.upper(): i for i in self.by_id}
        self.names: dict[str, list[tuple[str, str]]] = defaultdict(list)          # lower-cased label -> [(id, field)]
        self.postings: dict[str, dict[str, int]] = defaultdict(dict)
        self.length: dict[str, int] = {}
        for e in entities:
            for fld, vals in (("name", [e.get("name")]), ("symbol", [e.get("symbol")]), ("synonym", e.get("synonyms") or [])):
                for v in vals:
                    if v:
                        self.names[v.lower()].append((e["id"], fld))
            tf = Counter(tokens(" ".join([e.get("name") or "", e.get("symbol") or "", " ".join(e.get("synonyms") or []),
                                          e.get("definition") or ""])))
            self.length[e["id"]] = sum(tf.values())
            for t, n in tf.items():
                self.postings[t][e["id"]] = n
        self.avg = sum(self.length.values()) / max(len(self.length), 1)

    def identifier(self, q: str) -> str | None:
        q = q.strip()
        return self.upper.get(q.upper()) if _ID.match(q) else None

    def exact(self, q: str) -> list[tuple[str, str]]:
        """Entities whose name, symbol or synonym equals the query (case-insensitive): [(id, field)], names first."""
        order = {"name": 0, "symbol": 1, "synonym": 2}
        return sorted(set(self.names.get(q.strip().lower(), [])), key=lambda t: (order[t[1]], t[0]))

    def bm25(self, q: str, limit: int = 50, types: set[str] | None = None) -> list[tuple[str, float]]:
        n = len(self.length)
        score: dict[str, float] = defaultdict(float)
        for t in set(tokens(q)):
            post = self.postings.get(t)
            if not post:
                continue
            idf = math.log(1 + (n - len(post) + 0.5) / (len(post) + 0.5))
            for i, tf in post.items():
                score[i] += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * self.length[i] / self.avg))
        rows = [(i, s) for i, s in score.items() if types is None or self.by_id[i].get("type") in types]
        return sorted(rows, key=lambda t: (-t[1], t[0]))[:limit]
