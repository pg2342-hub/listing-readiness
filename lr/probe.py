"""Grader probe: run each task's verifier on (a) the untouched environment and (b) the reference solution.

A grader that passes the untouched environment rewards work that was never done (false positive).
A grader that fails the reference solution rejects correct work, or the task is broken (false negative).
No model calls; this is the cheap check that runs first.
"""
from __future__ import annotations

import argparse
import time

from .common import RESULTS, ensure_source, load_config, load_task, write_json
from .sandbox import Sandbox


def probe(name: str, root=None) -> dict:
    task = load_task(name, root)
    out = {"task": name, "image": task.image, "difficulty": task.difficulty, "category": task.category}

    with Sandbox(task.image) as box:
        out["untouched"] = box.verify(task.path, task.verifier_timeout)

    with Sandbox(task.image) as box:
        box.copy_in(task.path / "solution", "/solution")
        t0 = time.time()
        code, log = box.exec("bash /solution/solve.sh", timeout=task.agent_timeout)
        out["reference_solve"] = {"exit_code": code, "seconds": round(time.time() - t0, 1), "log_tail": log[-800:]}
        out["reference"] = box.verify(task.path, task.verifier_timeout)

    u, r = out["untouched"]["reward"], out["reference"]["reward"]
    out["flags"] = {
        "passes_untouched_work": u == 1.0,
        "rejects_reference_solution": r != 1.0,
        "verifier_did_not_report": u is None or r is None,
    }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks", nargs="*", help="task names (default: the whole submission)")
    args = ap.parse_args()
    cfg = load_config()
    ensure_source(cfg)
    for name in args.tasks or cfg["submission"]:
        res = probe(name)
        write_json(RESULTS / "probe" / f"{name}.json", res)
        print(name, res["flags"], flush=True)


if __name__ == "__main__":
    main()
