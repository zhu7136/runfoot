"""Lightweight Flux entry, staged source loading, original bounded PPO.

No external package installation, credentials, data changes or automatic retries.
The fixed public source commit contains the original verified checkpoint shards.
"""
import json
import time

START = time.time()
DEADLINE = START + 2400
print(json.dumps({"event": "lightweight_entry_entered"}), flush=True)

import argparse
import importlib.util
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

SOURCE_SHA = "7dfb74a7cd0a87640f9b57ae4727698dc3929ed6"
SOURCE_BRANCH = "aria/feet-clearance-10500-20261208"
SOURCE_URL = "https://github.com/zhu7136/runfoot.git"


def emit(event, **fields):
    print(json.dumps({"event": event, "elapsed_s": round(time.time() - START, 3), **fields}), flush=True)


def load_source(destination):
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    emit("source_clone_started", expected_commit=SOURCE_SHA)
    result = subprocess.run(["git", "clone", "--depth", "1", "--single-branch", "--branch", SOURCE_BRANCH,
                             SOURCE_URL, str(destination)], env=env, capture_output=True, text=True, timeout=120)
    if result.returncode:
        diagnostic = "\n".join(getattr(result, "stderr", "").splitlines()[-8:])[-2000:]
        diagnostic = re.sub(r"https?://\S+", "[URL_REDACTED]", diagnostic)
        diagnostic = re.sub(r"(?i)((?:token|password|secret|api[_-]?key)\s*[=:]\s*)\S+", r"\1[REDACTED]", diagnostic)
        diagnostic = re.sub(r"\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+)\b", "[REDACTED]", diagnostic)
        emit("source_clone_failed", exit_code=result.returncode, diagnostic=diagnostic)
        raise RuntimeError("Source clone failed")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=destination,
                                      text=True, timeout=10, stderr=subprocess.DEVNULL).strip()
    if revision != SOURCE_SHA:
        raise RuntimeError("Source revision changed; refusing to run")
    emit("source_clone_verified", commit=revision)


def invoke_source(destination, task):
    sys.path.insert(0, str(destination))
    spec = importlib.util.spec_from_file_location("bounded_full_pilot", destination / "train_feet10500_nomount.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Include source-fetch time in the existing ten-minute initialization bound.
    module.bootstrap.START = START
    module.bootstrap.DEADLINE = DEADLINE
    real_alarm = signal.alarm

    def capped_alarm(seconds):
        return real_alarm(min(seconds, max(1, int(DEADLINE - time.time())))) if seconds else real_alarm(0)

    signal.alarm = capped_alarm
    old_argv = sys.argv
    sys.argv = [str(destination / "train_feet10500_nomount.py"), "--expected-commit", SOURCE_SHA,
                "--task-id", task, "--num-envs", "4096"]
    try:
        emit("original_pilot_invocation_started", num_envs=4096, max_updates=500,
             training_max_seconds=1500, worker_hard_seconds=2400, init_max_seconds=600)
        return module.main()
    finally:
        sys.argv = old_argv
        signal.alarm = real_alarm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot-task", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"TASK_\d{8}_\d+", args.pilot_task):
        raise RuntimeError("Invalid pilot identity")
    destination = Path(__file__).resolve().parent / "verified-full-source"
    if destination.exists():
        raise RuntimeError("Source destination already exists; no retry permitted")
    load_source(destination)
    return invoke_source(destination, args.pilot_task)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        emit("lightweight_entry_failed", error_type=type(exc).__name__)
        raise SystemExit(1)