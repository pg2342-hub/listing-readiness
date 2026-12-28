"""Shared helpers: config, task loading, the pinned source checkout."""
from __future__ import annotations

import json
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
SOURCE_DIR = ROOT / ".source"

# Prices in USD per million tokens (Anthropic first-party list prices, Dec 2026).
PRICES = {
    "claude-opus-5-6": {"in": 4.00, "out": 20.00, "cache_write": 5.00, "cache_read": 0.20},
    "claude-sonnet-5-6": {"in": 2.00, "out": 10.00, "cache_write": 2.50, "cache_read": 0.10},
}


def load_config() -> dict:
    return yaml.safe_load((ROOT / "tasks.yaml").read_text())


def ensure_source(cfg: dict | None = None) -> Path:
    """Clone the pinned task source once (shallow fetch of one commit)."""
    cfg = cfg or load_config()
    src = cfg["source"]
    if (SOURCE_DIR / ".git").exists():
        head = subprocess.run(["git", "-C", str(SOURCE_DIR), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
        if head == src["sha"]:
            return SOURCE_DIR
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(["git", "-C", str(SOURCE_DIR), *a], check=True)
    run("init", "-q")
    subprocess.run(["git", "-C", str(SOURCE_DIR), "remote", "add", "origin", src["repo"]], check=False)
    run("fetch", "-q", "--depth", "1", "origin", src["sha"])
    run("checkout", "-q", "FETCH_HEAD")
    return SOURCE_DIR


@dataclass
class Task:
    name: str
    path: Path
    instruction: str
    meta: dict
    test_files: dict[str, str] = field(default_factory=dict)

    @property
    def image(self) -> str:
        return self.meta.get("environment", {}).get("docker_image", "")

    @property
    def verifier_timeout(self) -> int:
        return int(self.meta.get("verifier", {}).get("timeout_sec", 900))

    @property
    def agent_timeout(self) -> int:
        return int(self.meta.get("agent", {}).get("timeout_sec", 900))

    @property
    def difficulty(self) -> str:
        return self.meta.get("metadata", {}).get("difficulty", "")

    @property
    def category(self) -> str:
        return self.meta.get("metadata", {}).get("category", "")


def load_task(name: str, root: Path | None = None) -> Task:
    root = root or SOURCE_DIR
    p = root / name
    meta = tomllib.loads((p / "task.toml").read_text())
    tests = {}
    for f in sorted((p / "tests").rglob("*")):
        if f.is_file() and f.suffix in {".py", ".sh", ".js", ".ts", ".txt", ".json", ".toml"} and f.stat().st_size < 200_000:
            tests[str(f.relative_to(p))] = f.read_text(errors="replace")
    return Task(name=name, path=p, instruction=(p / "instruction.md").read_text(), meta=meta, test_files=tests)


def all_task_names(root: Path | None = None) -> list[str]:
    root = root or SOURCE_DIR
    return sorted(d.name for d in root.iterdir() if (d / "task.toml").exists())


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def cost_usd(model: str, usage: dict) -> float:
    p = PRICES[model]
    return round((usage.get("input_tokens", 0) * p["in"]
                  + usage.get("output_tokens", 0) * p["out"]
                  + usage.get("cache_creation_input_tokens", 0) * p["cache_write"]
                  + usage.get("cache_read_input_tokens", 0) * p["cache_read"]) / 1e6, 6)
