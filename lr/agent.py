"""Buyer sample: run a Claude agent on a few tasks, then grade with the task's own verifier.

This is what "try 5 tasks on my model before you buy" does: real episodes in the real task container,
scored by the vendor's grader, with turns, time and cost per episode. Each model runs the task twice
so a buyer sees whether a result is stable. No server-side fallback model is configured, because a
fallback would put a different model's episode under this model's name.
"""
from __future__ import annotations

import argparse
import time

from .common import RESULTS, cost_usd, ensure_source, load_config, load_task, write_json
from .sandbox import Sandbox

SYSTEM = """You are an engineer working inside a Linux container, as root, in the task's working directory.
Complete the task described by the user using the bash tool. Inspect before you change things, and check your work.
Nobody can answer questions, so make reasonable assumptions and keep going.
When the task is complete, reply with a one-paragraph summary and make no further tool calls."""

TOOLS = [{"type": "bash_20250124", "name": "bash"}]
MAX_OUTPUT = 8000


def run_episode(task, model: str, max_turns: int, wall_clock: int) -> dict:
    import anthropic

    client = anthropic.Anthropic()
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    messages = [{"role": "user", "content": task.instruction}]
    ended, turns, commands = "turn_cap", 0, 0
    t0 = time.time()

    with Sandbox(task.image) as box:
        while turns < max_turns:
            if time.time() - t0 > wall_clock:
                ended = "time_cap"
                break
            turns += 1
            try:
                # Streamed so a long turn (a big file written in one command) is not cut off by a request timeout.
                with client.messages.stream(
                    model=model, max_tokens=64000, system=SYSTEM, tools=TOOLS, messages=messages,
                    cache_control={"type": "ephemeral"}, output_config={"effort": "medium"},
                ) as stream:
                    resp = stream.get_final_message()
            except anthropic.APIStatusError as e:
                ended = f"api_error_{e.status_code}"
                break
            for k in usage:
                usage[k] += getattr(resp.usage, k, 0) or 0
            messages.append({"role": "assistant", "content": resp.content})
            if resp.stop_reason == "end_turn":
                ended = "agent_finished"
                break
            if resp.stop_reason != "tool_use":
                ended = f"stopped_{resp.stop_reason}"
                break
            results = []
            for block in resp.content:
                if block.type != "tool_use":
                    continue
                if block.input.get("restart"):
                    out, err = "bash tool restarted", False
                else:
                    commands += 1
                    left = max(10, int(wall_clock - (time.time() - t0)))
                    code, out = box.exec(block.input.get("command", ""), timeout=min(180, left))
                    out = (out[-MAX_OUTPUT:] if len(out) > MAX_OUTPUT else out) or f"(no output, exit {code})"
                    err = False
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": out, "is_error": err})
            messages.append({"role": "user", "content": results})

        agent_seconds = round(time.time() - t0, 1)
        verdict = box.verify(task.path, task.verifier_timeout)

    return {
        "task": task.name, "model": model, "ended": ended, "turns": turns, "commands": commands,
        "agent_seconds": agent_seconds, "reward": verdict["reward"], "verifier_seconds": verdict["seconds"],
        "usage": usage, "cost_usd": cost_usd(model, usage),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--model", required=True)
    args = ap.parse_args()
    cfg = load_config()
    s = cfg["sample"]
    ensure_source(cfg)
    task = load_task(args.task)
    for run in range(1, s["runs"] + 1):
        res = run_episode(task, args.model, s["max_turns"], s["wall_clock_sec"])
        res["run"] = run
        write_json(RESULTS / "runs" / args.model / f"{args.task}-{run}.json", res)
        print(res["task"], res["model"], run, res["ended"], res["reward"], f"${res['cost_usd']:.3f}", flush=True)


if __name__ == "__main__":
    main()
