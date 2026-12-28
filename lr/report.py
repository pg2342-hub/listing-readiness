"""Merge every check into one listing-readiness report (docs/data/listing.json) for the prototype."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date

from .common import ROOT, RESULTS, load_config, write_json

READY, FIX, HUMAN, SEND_BACK = "ready", "fix_before_listing", "human_review", "send_back"


def _load_dir(sub: str) -> dict[str, dict]:
    d = RESULTS / sub
    return {p.stem: json.loads(p.read_text()) for p in sorted(d.glob("*.json"))} if d.exists() else {}


def readiness(probe: dict | None, align: dict | None, dupes: list[dict], diag: dict | None = None,
              lint: list[dict] | None = None) -> tuple[str, list[dict]]:
    """Status plus the reasons a vendor sees. Grader faults send a task back; prompt gaps and overlaps need fixes."""
    reasons = []
    if probe:
        f = probe["flags"]
        if f["passes_untouched_work"]:
            reasons.append({"kind": "grader_passes_untouched", "level": SEND_BACK,
                            "text": "The grader gives full reward to the untouched environment, so an agent can pass without doing the task."})
        if f.get("verifier_did_not_report"):
            reasons.append({"kind": "grader_silent", "level": HUMAN,
                            "text": "The grader did not write a reward in one of the probe runs, so a person checks it."})
        elif f["rejects_reference_solution"]:
            reasons.append({"kind": "grader_rejects_reference", "level": SEND_BACK,
                            "text": "The grader fails the task's own reference solution, so correct work can be scored as a failure.",
                            **({"cause": diag["cause"], "fix": diag["fix"]} if diag else {})})
    if align and "error" in align:
        reasons.append({"kind": "review_incomplete", "level": HUMAN,
                        "text": "The automated prompt-grader review did not complete for this task "
                                f"({align['error'].replace('stop_reason=', 'model stop: ')}), so a person reviews it before listing."})
    if align:
        for fnd in align.get("findings", []):
            level = FIX if fnd["severity"] == "would_fail_a_reasonable_solution" else "note"
            reasons.append({"kind": "unstated_requirement", "level": level, "text": fnd["requirement"],
                            "instruction_says": fnd["instruction_says"], "test_file": fnd["test_file"],
                            "lines": [fnd["line_start"], fnd["line_end"]]})
    for x in lint or []:
        reasons.append({"kind": "structure" if x["level"] == "block" else "drift_risk",
                        "level": FIX if x["level"] == "block" else "note", "text": x["text"], "test_file": x.get("file")})
    for d in dupes:
        reasons.append({"kind": "near_duplicate", "level": FIX, "other": d["other"], "similarity": d["similarity"],
                        "text": f"Instruction overlaps {d['other']} ({d['similarity']:.2f} similarity, same category)."})
    levels = {r["level"] for r in reasons}
    status = next((lv for lv in (SEND_BACK, HUMAN, FIX) if lv in levels), READY)
    return status, reasons


def sample_summary(runs: list[dict]) -> dict:
    by = defaultdict(list)
    for r in runs:
        by[(r["model"], r["task"])].append(r)
    per_model = defaultdict(lambda: {"episodes": 0, "passed": 0, "cost_usd": 0.0, "agent_seconds": 0.0, "tasks": {}})
    for (model, task), rs in sorted(by.items()):
        m = per_model[model]
        rewards = [r["reward"] for r in sorted(rs, key=lambda r: r["run"])]
        m["tasks"][task] = {"rewards": rewards, "ended": [r["ended"] for r in sorted(rs, key=lambda r: r["run"])],
                            "turns": [r["turns"] for r in sorted(rs, key=lambda r: r["run"])],
                            "cost_usd": round(sum(r["cost_usd"] for r in rs), 4)}
        m["episodes"] += len(rs)
        m["passed"] += sum(1 for x in rewards if x == 1.0)
        m["cost_usd"] += sum(r["cost_usd"] for r in rs)
        m["agent_seconds"] += sum(r["agent_seconds"] for r in rs)
    for m in per_model.values():
        m["cost_usd"] = round(m["cost_usd"], 2)
        m["agent_seconds"] = round(m["agent_seconds"])
    return dict(per_model)


def difficulty_band(task_rewards: dict[str, list], task_ended: dict[str, list] | None = None) -> str:
    """Where a task sits for training: solved every time, never solved, in between (useful signal),
    or declined, when the model refused every episode, which says nothing about difficulty."""
    ends = [e for es in (task_ended or {}).values() for e in es]
    if ends and all(e == "stopped_refusal" for e in ends):
        return "declined"
    flat = [x for rs in task_rewards.values() for x in rs]
    if not flat:
        return "not_sampled"
    rate = sum(1 for x in flat if x == 1.0) / len(flat)
    return "always_solved" if rate == 1 else "never_solved" if rate == 0 else "sometimes_solved"


def build() -> dict:
    cfg = load_config()
    sha = cfg["source"]["sha"]
    base = cfg["source"]["repo"].rstrip("/") + f"/blob/{sha}"
    probes, aligns = _load_dir("probe"), _load_dir("align")
    dupes_doc = json.loads((RESULTS / "dupes.json").read_text()) if (RESULTS / "dupes.json").exists() else {"pairs": []}
    diag = json.loads((RESULTS / "diagnosis.json").read_text())["tasks"] if (RESULTS / "diagnosis.json").exists() else {}
    lint = json.loads((RESULTS / "lint.json").read_text()) if (RESULTS / "lint.json").exists() else {}
    runs = [json.loads(p.read_text()) for p in sorted((RESULTS / "runs").rglob("*.json"))] if (RESULTS / "runs").exists() else []
    sample = sample_summary(runs)

    tasks = []
    for name in cfg["submission"]:
        my_dupes = [{"other": p["b"] if p["a"] == name else p["a"], "similarity": p["similarity"]}
                    for p in dupes_doc["pairs"] if name in (p["a"], p["b"])]
        status, reasons = readiness(probes.get(name), aligns.get(name), my_dupes, diag.get(name), lint.get(name))
        for r in reasons:
            if r.get("test_file") and r.get("lines"):
                r["url"] = f"{base}/{name}/{r['test_file']}#L{r['lines'][0]}-L{r['lines'][1]}"
        pr = probes.get(name, {})
        rewards = {m: s["tasks"][name]["rewards"] for m, s in sample.items() if name in s["tasks"]}
        ended = {m: s["tasks"][name]["ended"] for m, s in sample.items() if name in s["tasks"]}
        tasks.append({
            "task": name, "category": pr.get("category"), "difficulty": pr.get("difficulty"),
            "status": status, "reasons": reasons, "url": f"{base}/{name}",
            "probe": {k: (pr[k]["reward"] if k in pr else None) for k in ("untouched", "reference")},
            "probe_seconds": round(sum(pr[k]["seconds"] for k in ("untouched", "reference") if k in pr), 1) if pr else None,
            "checked": {"probe": name in probes, "align": name in aligns},
            "sample": rewards, "sample_ended": ended, "band": difficulty_band(rewards, ended),
        })

    counts = defaultdict(int)
    for t in tasks:
        counts[t["status"]] += 1
    review_cost = round(sum(a.get("cost_usd", 0) for a in aligns.values()), 2)
    return {
        "generated": date.today().isoformat(), "source": {"repo": cfg["source"]["repo"], "sha": sha},
        "summary": {"tasks": len(tasks), READY: counts[READY], FIX: counts[FIX], HUMAN: counts[HUMAN], SEND_BACK: counts[SEND_BACK],
                    "unstated_requirements": sum(len(a.get("findings", [])) for a in aligns.values()),
                    "unverified_findings_dropped": sum(a.get("dropped_unverified", 0) for a in aligns.values()),
                    "review_cost_usd": review_cost},
        "duplicates": dupes_doc, "sample": sample, "sample_config": cfg["sample"], "tasks": tasks,
    }


def main() -> None:
    report = build()
    write_json(ROOT / "docs" / "data" / "listing.json", report)
    s = report["summary"]
    print(f"{s['tasks']} tasks: {s[READY]} ready, {s[FIX]} fix, {s[HUMAN]} human review, {s[SEND_BACK]} send back")


if __name__ == "__main__":
    main()
