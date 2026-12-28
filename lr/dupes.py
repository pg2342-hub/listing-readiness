"""Near-duplicate tasks: TF-IDF cosine similarity of instructions across the whole public set.

A buyer paying per task wants distinct tasks; a vendor wants to know before a reviewer does.
Pure code, no model calls.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .common import RESULTS, all_task_names, ensure_source, load_config, load_task, write_json

_tok = re.compile(r"[a-z][a-z0-9_]+")
STOP = set("""a an and are as at be by can do does for from has have how if in into is it its of on or that the this
to was were will with you your use using should must file files make sure each all any not then than so
which when what where only also may one two new create write run""".split())


def tokens(text: str) -> list[str]:
    return [t for t in _tok.findall(text.lower()) if t not in STOP and len(t) > 2]


def tfidf(docs: dict[str, list[str]]) -> dict[str, dict[str, float]]:
    n = len(docs)
    df = Counter(t for toks in docs.values() for t in set(toks))
    vecs = {}
    for name, toks in docs.items():
        tf = Counter(toks)
        v = {t: (c / len(toks)) * math.log((1 + n) / (1 + df[t])) for t, c in tf.items()} if toks else {}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs[name] = {t: x / norm for t, x in v.items()}
    return vecs


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(t, 0.0) for t, x in a.items())


def pairs(vecs: dict[str, dict[str, float]], same_category: float, any_category: float,
          category: dict[str, str] | None = None) -> list[dict]:
    """Flag a pair when instructions are similar and the tasks share a category, or very similar regardless.

    Word overlap alone is noisy (two "find the secret" tasks can test different skills), so the
    lower bar only applies inside one category.
    """
    category = category or {}
    names = sorted(vecs)
    out = []
    for i, x in enumerate(names):
        for y in names[i + 1:]:
            s = cosine(vecs[x], vecs[y])
            same = bool(category) and category.get(x) == category.get(y)
            if s >= any_category or (same and s >= same_category):
                out.append({"a": x, "b": y, "similarity": round(s, 3), "same_category": same})
    return sorted(out, key=lambda p: -p["similarity"])


def main() -> None:
    cfg = load_config()
    ensure_source(cfg)
    names = all_task_names()
    tasks = {n: load_task(n) for n in names}
    vecs = tfidf({n: tokens(t.instruction) for n, t in tasks.items()})
    th = cfg["duplicates"]
    found = pairs(vecs, th["same_category"], th["any_category"], {n: t.category for n, t in tasks.items()})
    write_json(RESULTS / "dupes.json", {"thresholds": th, "tasks_compared": len(names), "pairs": found})
    for p in found:
        print(p)


if __name__ == "__main__":
    main()
