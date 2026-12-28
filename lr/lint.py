"""Code-only listing checks a vendor gets in seconds, before any container or model runs.

Structure: the files a Harbor task needs, and a grader that writes a reward.
Drift risk: steps that install whatever a live package index or mirror serves on the day the task runs,
which is how a task that passed when it was written stops passing months later.
The same rules run in the browser on the demo page (docs/lint.js), so keep the two in step.
"""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from .common import RESULTS, ensure_source, load_config, SOURCE_DIR, write_json

PIP = re.compile(r"\bpip3?\s+install\b([^\n;&|]*)")
APT_PIN = re.compile(r"\b[a-z0-9][a-z0-9.+-]*=\d[^\s\\]*")
CLONE = re.compile(r"\bgit\s+clone\b([^\n;&|]*)")
REMOTE = r"(?:https?://|git@)(?!localhost|127\.0\.0\.1|astral\.sh)"
NET_IN_TEST = re.compile(r"[\"']" + REMOTE + r"|(?:wget|curl)[^\n]*\s" + REMOTE)


def _unpinned_pip(args: str) -> list[str]:
    toks = [t for t in args.split() if not t.startswith("-") or t in ("-e",)]
    out, skip = [], False
    for t in toks:
        if t == "-e":
            skip = True
            continue
        if skip or t in (".", "./"):
            out.append("local package")
            skip = False
            continue
        if t.startswith(("-r", "http")) or "==" in t or t.endswith((".whl", ".txt")):
            continue
        out.append(t)
    return out


def lint_files(files: dict[str, str]) -> list[dict]:
    """files maps a path inside the task folder to its text. Returns findings with level block or warn."""
    f = []
    add = lambda level, kind, text, where=None: f.append({"level": level, "kind": kind, "text": text, **({"file": where} if where else {})})
    if not files.get("instruction.md", "").strip():
        add("block", "structure", "instruction.md is missing or empty.")
    meta = {}
    if "task.toml" not in files:
        add("block", "structure", "task.toml is missing.")
    else:
        try:
            meta = tomllib.loads(files["task.toml"])
        except tomllib.TOMLDecodeError as e:
            add("block", "structure", f"task.toml does not parse ({e}).", "task.toml")
        for sect, key in (("metadata", "difficulty"), ("metadata", "category"), ("verifier", "timeout_sec"), ("agent", "timeout_sec")):
            if meta and key not in meta.get(sect, {}):
                add("block", "structure", f"task.toml has no [{sect}] {key}.", "task.toml")
    if "environment/Dockerfile" not in files and not meta.get("environment", {}).get("docker_image"):
        add("block", "structure", "No environment/Dockerfile and no docker_image in task.toml.")
    test_sh = files.get("tests/test.sh")
    if test_sh is None:
        add("block", "structure", "tests/test.sh is missing.")
    elif "reward" not in test_sh:
        add("block", "structure", "tests/test.sh never writes a reward file, so the run cannot be scored.", "tests/test.sh")
    if "solution/solve.sh" not in files:
        add("block", "structure", "solution/solve.sh is missing, so nobody can confirm the task is solvable.")

    for path, text in files.items():
        if not path.startswith(("solution/", "tests/")):
            continue  # environment/ is baked into the pinned image, so it cannot drift after publishing
        for m in PIP.finditer(text):
            loose = _unpinned_pip(m.group(1))
            local = [x for x in loose if x.startswith("local package")]
            named = sorted(set(loose) - set(local))
            if named:
                add("warn", "drift", f"Installs {', '.join(named)} without a pinned version.", path)
            if local:
                add("warn", "drift", "Installs a local package, which pulls its dependencies at whatever versions are current that day.", path)
        pins = []
        for am in re.finditer(r"\bapt(-get)?\s+install\b", text):
            block = re.split(r"(?<!\\)\n(?!\s)", text[am.start():], maxsplit=1)[0]
            pins += APT_PIN.findall(block)
        pins = list(dict.fromkeys(p.rstrip(";,)") for p in pins))
        if pins:
            add("warn", "drift", f"Pins {len(pins)} exact package version{'s' if len(pins) > 1 else ''} against a live apt mirror ({', '.join(pins)}); the step fails once the mirror moves on.", path)
        for m in CLONE.finditer(text):
            remote = re.search(REMOTE, m.group(1))
            if remote and "--branch" not in m.group(1) and "-b " not in m.group(1) and "checkout" not in text[m.end():m.end() + 200]:
                add("warn", "drift", "Clones a repository at whatever its default branch holds today.", path)
        if path.startswith("tests/") and path.endswith(".py") and NET_IN_TEST.search(text):
            add("warn", "drift", "The grader downloads code during grading, so the score can change when that code changes.", path)
    seen, out = set(), []
    for x in f:
        k = (x["text"], x.get("file"))
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def task_files(task_dir: Path) -> dict[str, str]:
    out = {}
    for p in sorted(task_dir.rglob("*")):
        if p.is_file() and p.stat().st_size < 200_000 and p.suffix in ("", ".md", ".toml", ".sh", ".py", ".txt") or p.name == "Dockerfile":
            try:
                out[str(p.relative_to(task_dir))] = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                pass
    return out


def main() -> None:
    cfg = load_config()
    ensure_source(cfg)
    res = {name: lint_files(task_files(SOURCE_DIR / name)) for name in cfg["submission"]}
    write_json(RESULTS / "lint.json", res)
    for name, fs in res.items():
        print(f"{name:30} " + "; ".join(f"[{x['level']}] {x['text']} ({x.get('file','')})" for x in fs))


if __name__ == "__main__":
    main()
