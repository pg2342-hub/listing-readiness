"""Prompt-grader alignment: requirements the tests enforce that the instruction never states.

One Claude review per task, sent through the Message Batches API (non-interactive, half price).
Code then checks every finding: its quote must appear inside the cited lines of the cited test file,
or the finding is dropped. Published results keep the file and line reference and a paraphrase,
never the quote, so the task's tests are not copied into this repo.
"""
from __future__ import annotations

import argparse
import json
import re
import time

from .common import RESULTS, ensure_source, load_config, load_task, write_json, cost_usd

SYSTEM = """You review reinforcement-learning tasks before they are listed for sale to AI labs.
Each task has an instruction an agent reads and tests that grade the agent's final state.
Your job: find requirements the tests enforce that a careful, capable agent could not know from the instruction.
That includes exact file paths, names, formats, values, thresholds, or behaviors that the tests check
but the instruction does not state, states differently, or leaves ambiguous in a way the tests resolve one way.
Do not report requirements the instruction states, or that any competent solution would satisfy anyway
(standard library behavior, obvious conventions). Do not report test setup code. Be strict: when unsure, leave it out.
For each finding, quote a short exact snippet (under 150 characters) from the test file that enforces it,
copied character for character from the numbered lines, without the line-number prefix."""

SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "requirement": {"type": "string", "description": "What the tests require, in one plain sentence."},
                    "instruction_says": {"type": "string", "description": "What the instruction says about it, or 'nothing'."},
                    "test_file": {"type": "string"},
                    "line_start": {"type": "integer"},
                    "line_end": {"type": "integer"},
                    "quote": {"type": "string"},
                    "severity": {"type": "string", "enum": ["would_fail_a_reasonable_solution", "minor"]},
                },
                "required": ["requirement", "instruction_says", "test_file", "line_start", "line_end", "quote", "severity"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["findings"],
    "additionalProperties": False,
}


def numbered(text: str) -> str:
    return "\n".join(f"{i:4d}| {line}" for i, line in enumerate(text.splitlines(), 1))


def build_prompt(task) -> str:
    parts = [f"<instruction>\n{task.instruction}\n</instruction>"]
    for path, body in task.test_files.items():
        parts.append(f'<test_file path="{path}">\n{numbered(body)}\n</test_file>')
    return "\n\n".join(parts)


_ws = re.compile(r"\s+")


def verify_finding(f: dict, test_files: dict[str, str]) -> bool:
    """True if the quote really appears within (a small window around) the cited lines."""
    body = test_files.get(f["test_file"])
    if body is None:
        return False
    lines = body.splitlines()
    lo, hi = max(1, f["line_start"] - 2), min(len(lines), f["line_end"] + 2)
    if lo > hi:
        return False
    window = _ws.sub(" ", " ".join(lines[lo - 1:hi]))
    quote = _ws.sub(" ", f["quote"]).strip()
    return bool(quote) and quote in window


def request_params(task, model: str) -> dict:
    return {
        "model": model,
        "max_tokens": 16000,
        "system": SYSTEM,
        "output_config": {"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        "messages": [{"role": "user", "content": build_prompt(task)}],
    }


def review(tasks: dict, model: str) -> dict[str, dict]:
    """Send one review per task through the Message Batches API and keep only findings whose quote checks out."""
    import anthropic
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    client = anthropic.Anthropic()
    batch = client.messages.batches.create(requests=[
        Request(custom_id=n, params=MessageCreateParamsNonStreaming(**request_params(t, model)))
        for n, t in tasks.items()
    ])
    print("batch", batch.id, flush=True)
    while client.messages.batches.retrieve(batch.id).processing_status != "ended":
        time.sleep(30)

    outs = {}
    for res in client.messages.batches.results(batch.id):
        name = res.custom_id
        task = tasks[name]
        out = {"task": name, "model": model}
        if res.result.type != "succeeded":
            out["error"] = res.result.type
        else:
            msg = res.result.message
            usage = msg.usage.model_dump()
            out["cost_usd"] = round(cost_usd(model, usage) / 2, 6)  # batch price is half
            if msg.stop_reason != "end_turn":
                out["error"] = f"stop_reason={msg.stop_reason}"
            else:
                text = next(b.text for b in reversed(msg.content) if b.type == "text")
                raw = json.loads(text)["findings"]
                kept, dropped = [], 0
                for f in raw:
                    if verify_finding(f, task.test_files):
                        kept.append({k: f[k] for k in ("requirement", "instruction_says", "test_file", "line_start", "line_end", "severity")})
                    else:
                        dropped += 1
                out["findings"] = kept
                out["dropped_unverified"] = dropped
        outs[name] = out
    return outs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks", nargs="*")
    args = ap.parse_args()
    cfg = load_config()
    ensure_source(cfg)
    names = args.tasks or cfg["submission"]
    outs = review({n: load_task(n) for n in names}, cfg["review_model"])
    for name, out in outs.items():
        write_json(RESULTS / "align" / f"{name}.json", out)
        print(name, len(out.get("findings", [])), out.get("error", ""), flush=True)
    print(f"total ${sum(o.get('cost_usd', 0) for o in outs.values()):.2f}")


if __name__ == "__main__":
    main()
