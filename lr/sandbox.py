"""A task container: start it, run commands in it, run the task's own verifier."""
from __future__ import annotations

import subprocess
import time
import uuid
from pathlib import Path


class Sandbox:
    def __init__(self, image: str):
        self.image = image
        self.name = f"lr-{uuid.uuid4().hex[:10]}"

    def __enter__(self) -> "Sandbox":
        subprocess.run(["docker", "pull", "-q", self.image], check=True, capture_output=True)
        subprocess.run(["docker", "run", "-d", "--name", self.name, "--entrypoint", "sleep",
                        self.image, "infinity"], check=True, capture_output=True)
        return self

    def __exit__(self, *exc) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)

    def exec(self, command: str, timeout: int = 120) -> tuple[int, str]:
        """Run a shell command in the container's working directory. Returns (exit code, output)."""
        try:
            p = subprocess.run(["docker", "exec", self.name, "bash", "-lc", command],
                               capture_output=True, text=True, timeout=timeout, errors="replace")
            return p.returncode, (p.stdout + p.stderr)
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
            return 124, out + f"\n[timed out after {timeout}s]"

    def copy_in(self, src: Path, dest: str) -> None:
        self.exec(f"mkdir -p {dest}")
        subprocess.run(["docker", "cp", f"{src}/.", f"{self.name}:{dest}"], check=True, capture_output=True)

    def verify(self, task_dir: Path, timeout: int) -> dict:
        """Run the task's own tests/test.sh the way the Harbor harness does, and read the reward."""
        self.copy_in(task_dir / "tests", "/tests")
        self.exec("mkdir -p /logs/verifier && rm -f /logs/verifier/reward.txt")
        t0 = time.time()
        code, out = self.exec("bash /tests/test.sh", timeout=timeout)
        _, reward = self.exec("cat /logs/verifier/reward.txt 2>/dev/null")
        reward = reward.strip()
        return {
            "reward": float(reward) if reward.replace(".", "", 1).isdigit() else None,
            "exit_code": code,
            "seconds": round(time.time() - t0, 1),
            "log_tail": out[-1500:],
        }
