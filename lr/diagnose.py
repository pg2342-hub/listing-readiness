"""Re-run a flagged task's reference solution, then a follow-up command, and print everything.

Used to explain a grader-probe flag to the vendor (what broke and why) instead of only reporting it.
"""
from __future__ import annotations

import argparse

from .common import ensure_source, load_config, load_task
from .sandbox import Sandbox


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("command", help="shell command to run after the reference solution")
    args = ap.parse_args()
    ensure_source(load_config())
    task = load_task(args.task)
    with Sandbox(task.image) as box:
        box.copy_in(task.path / "solution", "/solution")
        code, log = box.exec("bash /solution/solve.sh", timeout=task.agent_timeout)
        print(f"--- solve.sh exit {code}\n{log[-3000:]}")
        code, log = box.exec(args.command, timeout=1200)
        print(f"--- command exit {code}\n{log[-12000:]}")


if __name__ == "__main__":
    main()
