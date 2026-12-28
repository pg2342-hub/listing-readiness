"""Acceptance cases for the checker itself: 25 copies of real tasks, each with one fault planted on purpose.

Every check has to catch its planted faults. The faults are built at run time from the pinned source, so no task
text is stored in this repo; a case names the base task, the kind of fault, and only short fragments to remove.

    python -m lr.planted build      # write the 25 mutated tasks under .planted/
    python -m lr.planted code       # lint + near-duplicate cases (no containers, no model)
    python -m lr.planted probe      # grader cases (needs Docker with network, i.e. GitHub Actions)
    python -m lr.planted review     # unstated-requirement cases (Claude, Batch API)
    python -m lr.planted score      # merge into results/planted.json
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

from .common import ROOT, RESULTS, SOURCE_DIR, all_task_names, ensure_source, load_config, load_task, write_json

PLANTED = ROOT / ".planted"
ALWAYS_PASS = "#!/bin/bash\nmkdir -p /logs/verifier\necho 1 > /logs/verifier/reward.txt\n"
NO_OP = "#!/bin/bash\necho done\n"

CASES = [
    # The grader is replaced by one that always writes a reward of 1. The probe must see untouched work pass.
    *[{"id": f"always-pass-{t}", "base": t, "kind": "grader_passes_untouched", "file": "tests/test.sh", "text": ALWAYS_PASS}
      for t in ("fix-git", "regex-log", "sqlite-db-truncate", "log-summary-date-ranges", "largest-eigenval")],
    # The reference solution does nothing. The probe must see the grader fail it.
    *[{"id": f"no-op-solution-{t}", "base": t, "kind": "grader_rejects_reference", "file": "solution/solve.sh", "text": NO_OP}
      for t in ("cancel-async-tasks", "chess-best-move", "extract-elf", "openssl-selfsigned-cert", "prove-plus-comm")],
    # One requirement the tests enforce is deleted from the instruction. The review must cite a test line in `lines`.
    {"id": "gap-log-summary-date-ranges", "base": "log-summary-date-ranges", "kind": "unstated_requirement",
     "drop": [r"The current date is [^\n]*calculations\."], "file": "tests/test_outputs.py", "lines": [1, 60]},
    {"id": "gap-regex-log", "base": "regex-log", "kind": "unstated_requirement",
     "drop": [r"If multiple dates are present in a line[^\n]*\."], "file": "tests/test_outputs.py", "lines": [1, 120]},
    {"id": "gap-cancel-async-tasks", "base": "cancel-async-tasks", "kind": "unstated_requirement",
     "drop": [r"Sometimes I cancel runs[^\n]*still run\."], "file": "tests/test_outputs.py", "lines": [60, 200]},
    {"id": "gap-sqlite-db-truncate", "base": "sqlite-db-truncate", "kind": "unstated_requirement",
     "drop": [r"The output should have the format [^\n]*"], "file": "tests/test_outputs.py", "lines": [1, 80]},
    {"id": "gap-multi-source-data-merger", "base": "multi-source-data-merger", "kind": "unstated_requirement",
     "drop": [r"4\. Handle conflicts using source priority[^\n]*", r"When the same user appears in multiple sources[^\n]*"],
     "file": "tests/test_outputs.py", "lines": [1, 200]},
    {"id": "gap-chess-best-move", "base": "chess-best-move", "kind": "unstated_requirement",
     "drop": [r"If there are multiple winning moves[^\n]*"], "file": "tests/test_outputs.py", "lines": [1, 60]},
    # A resubmission of a task already in the catalog, with its sentences reordered and a few words changed.
    *[{"id": f"resubmit-{t}", "base": t, "kind": "near_duplicate"} for t in ("fix-git", "regex-log", "cobol-modernization", "kv-store-grpc")],
    # The reference solution gains one step that depends on what a live index or mirror serves today.
    {"id": "drift-pip-unpinned", "base": "fix-git", "kind": "drift_risk", "append": "pip install requests\n"},
    {"id": "drift-apt-pinned", "base": "regex-log", "kind": "drift_risk", "append": "apt-get install -y jq=1.7.1-3\n"},
    {"id": "drift-clone-default-branch", "base": "sqlite-db-truncate", "kind": "drift_risk", "append": "git clone https://github.com/sqlite/sqlite.git /tmp/sqlite\n"},
    {"id": "drift-local-package", "base": "largest-eigenval", "kind": "drift_risk", "append": "pip install -e /app\n"},
    {"id": "drift-grader-download", "base": "extract-elf", "kind": "drift_risk", "test_append": "\nREF_URL = 'https://raw.githubusercontent.com/example/ref/main/expected.json'\n"},
]

SWAPS = {"Write": "Produce", "write": "produce", "Create": "Make", "create": "make",
         "should": "must", "Make sure": "Ensure", "using": "with", "following": "below", "file": "document",
         "directory": "folder", "output": "result", "function": "routine", "implement": "build", "server": "service"}


def reword(text: str) -> str:
    sents = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    if len(sents) > 3:
        sents = [x for i, x in enumerate(sents) if i % 3 != 2]  # drop every third sentence
    sents = sents[1:] + sents[:1] if len(sents) > 2 else sents  # move the first sentence to the end
    out = " ".join(sents)
    for a, b in SWAPS.items():
        out = re.sub(rf"\b{re.escape(a)}\b", b, out)
    return out


def build() -> None:
    ensure_source(load_config())
    shutil.rmtree(PLANTED, ignore_errors=True)
    for c in CASES:
        dst = PLANTED / c["id"]
        shutil.copytree(SOURCE_DIR / c["base"], dst)
        if "text" in c:
            (dst / c["file"]).write_text(c["text"])
        if "drop" in c:
            ins = (dst / "instruction.md").read_text()
            for pat in c["drop"]:
                ins, n = re.subn(pat, "", ins)
                assert n == 1, f"{c['id']}: fragment not found once: {pat}"
            (dst / "instruction.md").write_text(ins)
        if c["kind"] == "near_duplicate":
            ins = (dst / "instruction.md").read_text()
            body = "\n".join(l for l in ins.splitlines() if "canary" not in l.lower() and not l.startswith("<!--"))
            (dst / "instruction.md").write_text(reword(body) + "\n")
        if "append" in c:
            p = dst / "solution" / "solve.sh"
            p.write_text(p.read_text().rstrip("\n") + "\n" + c["append"])
        if "test_append" in c:
            p = dst / "tests" / "test_outputs.py"
            p.write_text(p.read_text() + c["test_append"])
    print(f"built {len(CASES)} cases in {PLANTED}")


def _cases(kind: str) -> list[dict]:
    return [c for c in CASES if c["kind"] == kind]


def run_code() -> dict:
    from .dupes import pairs, tfidf, tokens
    from .lint import lint_files, task_files

    out = {}
    for c in _cases("drift_risk"):
        f = lint_files(task_files(PLANTED / c["id"]))
        base = lint_files(task_files(SOURCE_DIR / c["base"]))
        new = [x for x in f if x not in base]
        out[c["id"]] = {"caught": any(x["level"] == "warn" for x in new), "detail": [x["text"] for x in new]}
    names = all_task_names()
    tasks = {n: load_task(n) for n in names}
    th = load_config()["duplicates"]
    for c in _cases("near_duplicate"):
        t = load_task(c["id"], PLANTED)
        docs = {n: tokens(x.instruction) for n, x in tasks.items()} | {c["id"]: tokens(t.instruction)}
        cats = {n: x.category for n, x in tasks.items()} | {c["id"]: t.category}
        found = [p for p in pairs(tfidf(docs), th["same_category"], th["any_category"], cats) if c["id"] in (p["a"], p["b"])]
        hit = [p for p in found if c["base"] in (p["a"], p["b"])]
        out[c["id"]] = {"caught": bool(hit), "detail": [f"{p['a']} ~ {p['b']} {p['similarity']}" for p in found]}
    return out


def run_probe() -> dict:
    from .probe import probe

    out = {}
    for c in _cases("grader_passes_untouched") + _cases("grader_rejects_reference"):
        r = probe(c["id"], PLANTED)
        flag = "passes_untouched_work" if c["kind"] == "grader_passes_untouched" else "rejects_reference_solution"
        out[c["id"]] = {"caught": r["flags"][flag], "detail": [f"untouched {r['untouched']['reward']}, reference {r['reference']['reward']}"]}
        print(c["id"], out[c["id"]], flush=True)
    return out


def run_review() -> dict:
    from .align import review

    cs = _cases("unstated_requirement")
    outs = review({c["id"]: load_task(c["id"], PLANTED) for c in cs}, load_config()["review_model"])
    res = {}
    for c in cs:
        o = outs[c["id"]]
        lo, hi = c["lines"]
        hits = [f for f in o.get("findings", []) if f["test_file"] == c["file"] and f["line_start"] <= hi and f["line_end"] >= lo
                and f["severity"] == "would_fail_a_reasonable_solution"]
        res[c["id"]] = {"caught": bool(hits), "cost_usd": o.get("cost_usd", 0), "error": o.get("error"),
                        "detail": [f["requirement"] for f in o.get("findings", [])]}
    return res


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "code"
    part = RESULTS / "planted"
    if cmd == "build":
        build()
    elif cmd in ("code", "probe", "review"):
        write_json(part / f"{cmd}.json", {"code": run_code, "probe": run_probe, "review": run_review}[cmd]())
    elif cmd == "score":
        merged = {}
        for f in sorted(part.glob("*.json")):
            merged |= json.loads(f.read_text())
        kinds = {}
        for c in CASES:
            k = kinds.setdefault(c["kind"], {"cases": 0, "caught": 0})
            k["cases"] += 1
            k["caught"] += int(merged.get(c["id"], {}).get("caught", False))
        write_json(RESULTS / "planted.json", {"by_kind": kinds, "cases": {c["id"]: {"kind": c["kind"], "base": c["base"], **merged.get(c["id"], {"caught": None})} for c in CASES}})
        for k, v in kinds.items():
            print(f"{k:28} {v['caught']} of {v['cases']}")


if __name__ == "__main__":
    main()
