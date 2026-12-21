"""Run a noninteractive black-box command for the simulation."""

import os
from pathlib import Path
import signal
import subprocess


def run_harness(command: list[str], workspace: Path, timeout_seconds: int) -> str:
    """Run once with minimal environment and return the outcome."""
    try:
        process = subprocess.Popen(
            command,
            cwd=workspace,
            env={"PATH": os.environ.get("PATH", os.defpath)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (OSError, ValueError):
        return "error"

    try:
        return "success" if process.wait(timeout=timeout_seconds) == 0 else "error"
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        return "timeout"
