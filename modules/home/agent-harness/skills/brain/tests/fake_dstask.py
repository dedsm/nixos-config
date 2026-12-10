"""A stand-in for the dstask binary, for tests that must not depend on dstask.

Run as `fake_dstask.py [args...]`; the behaviour comes from the environment:

  FAKE_DSTASK_MODE   json (default)  print the tasks as JSON, exit 0
                     exit1           print an error on stderr, exit 1
                     timeout         sleep FAKE_DSTASK_SLEEP seconds (default 60)
                     badjson         print something that is not JSON, exit 0
                     context-empty   a context is active: print [] unless the
                                     arguments carry `--` (which bypasses it)
  FAKE_DSTASK_TASKS  a JSON file holding the task list (default: two sample tasks)
  FAKE_DSTASK_RESOLVED  a JSON file for `show-resolved` (default: no resolved tasks)
  FAKE_DSTASK_ARGV   append each invocation's arguments, one JSON line, to this file

`install(directory, mode)` writes an executable `dstask` shim into `directory`
that runs this script in that mode, for putting on PATH or in BRAIN_DSTASK.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

MODES = ("json", "exit1", "timeout", "badjson", "context-empty")

SAMPLE_TASKS = [
    {"uuid": "00000000-0000-4000-8000-000000000001", "status": "pending", "id": 1,
     "summary": "send project-x notes to pat-doe", "notes": "", "tags": ["pat-doe"],
     "project": "project-x", "priority": "P2",
     "created": "2026-11-20T09:00:00+01:00", "resolved": "0001-01-01T00:00:00Z",
     "due": "0001-01-01T00:00:00Z"},
    {"uuid": "00000000-0000-4000-8000-000000000002", "status": "active", "id": 2,
     "summary": "review example-goal milestones", "notes": "", "tags": [],
     "project": "", "priority": "P1",
     "created": "2026-11-28T09:00:00+01:00", "resolved": "0001-01-01T00:00:00Z",
     "due": "2026-12-05T00:00:00+01:00"},
]


def _tasks() -> list:
    path = os.environ.get("FAKE_DSTASK_TASKS")
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return SAMPLE_TASKS


def _resolved() -> list:
    path = os.environ.get("FAKE_DSTASK_RESOLVED")
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else []


def main(argv: list) -> int:
    log = os.environ.get("FAKE_DSTASK_ARGV")
    if log:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(argv) + "\n")
    mode = os.environ.get("FAKE_DSTASK_MODE", "json")
    if mode == "json":
        print(json.dumps(_resolved() if argv[:1] == ["show-resolved"] else _tasks(), indent=2))
        return 0
    if mode == "exit1":
        print("dstask: simulated failure", file=sys.stderr)
        return 1
    if mode == "timeout":
        time.sleep(float(os.environ.get("FAKE_DSTASK_SLEEP", "60")))
        return 0
    if mode == "badjson":
        print("[{not json")
        return 0
    if mode == "context-empty":
        print(json.dumps(_tasks() if "--" in argv else [], indent=2))
        return 0
    print(f"fake_dstask: unknown FAKE_DSTASK_MODE {mode!r}", file=sys.stderr)
    return 2


def install(directory: str | Path, mode: str = "json", tasks: str | Path | None = None,
            resolved: str | Path | None = None) -> Path:
    """Write an executable `dstask` shim into `directory`; returns its path."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    shim = directory / "dstask"
    lines = ["#!/bin/sh", f"FAKE_DSTASK_MODE={mode}", "export FAKE_DSTASK_MODE"]
    if tasks is not None:
        lines += [f"FAKE_DSTASK_TASKS='{tasks}'", "export FAKE_DSTASK_TASKS"]
    if resolved is not None:
        lines += [f"FAKE_DSTASK_RESOLVED='{resolved}'", "export FAKE_DSTASK_RESOLVED"]
    lines.append(f"exec '{sys.executable}' '{Path(__file__).resolve()}' \"$@\"")
    shim.write_text("\n".join(lines) + "\n", encoding="utf-8")
    shim.chmod(0o755)
    return shim


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
