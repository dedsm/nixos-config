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

`install(directory, mode)` puts an executable `dstask` into `directory` that
runs this script in that mode, for putting on PATH or in BRAIN_DSTASK. It is a
symlink to one shim per test process, with the mode and files in a sidecar
(`dstask.json`): macOS assesses every executable with new content on its first
run (~130 ms), so a shim whose text named each test's files would pay that in
every test. The sidecar's values are the defaults; the variables above win.

`run_inproc(cmd, kwargs)` is `subprocess.run(cmd, **kwargs)` of an installed
shim without the process: what a fast test's in-process CLI call runs instead
(`Sandbox.inproc`), the same output, exit code and argv log. The `timeout` mode
still runs the real shim, so that a timeout really elapses.
"""

from __future__ import annotations

import json
import os
import sys
import time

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


_CONF: dict = {}


def _setting(name: str, default=None):
    """FAKE_DSTASK_<NAME> from the environment, else the shim's sidecar."""
    return os.environ.get(f"FAKE_DSTASK_{name.upper()}") or _CONF.get(name) or default


def _tasks() -> list:
    path = _setting("tasks")
    if path:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return SAMPLE_TASKS


def _resolved() -> list:
    path = _setting("resolved")
    if not path:
        return []
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _load_sidecar(shim: str) -> None:
    sidecar = shim + ".json"
    if os.path.exists(sidecar):
        with open(sidecar, encoding="utf-8") as fh:
            _CONF.update(json.load(fh))


def main(argv: list) -> int:
    if argv[:1] == ["--shim"]:          # run through an installed shim: its sidecar
        _load_sidecar(argv[1])
        argv = argv[2:]
    log = os.environ.get("FAKE_DSTASK_ARGV")
    if log:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(argv) + "\n")
    mode = _setting("mode", "json")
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


def run_inproc(cmd: list, kwargs: dict):
    """`subprocess.run(cmd, **kwargs)` where cmd[0] is a shim `install` made:
    main() in this process under the call's environment, its output captured.
    None in the `timeout` mode: the caller runs the real shim."""
    import contextlib  # noqa: PLC0415 — not on the fake's own start-up path
    import io  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    env = kwargs.get("env")
    saved = dict(os.environ)
    if env is not None:
        os.environ.clear()
        os.environ.update(env)
    try:
        _CONF.clear()
        _load_sidecar(str(cmd[0]))
        if _setting("mode", "json") == "timeout":
            return None
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(a) for a in cmd[1:]])
    finally:
        _CONF.clear()
        if env is not None:
            os.environ.clear()
            os.environ.update(saved)
    stdout, stderr = out.getvalue(), err.getvalue()
    if not (kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding")):
        stdout, stderr = stdout.encode(), stderr.encode()
    if not (kwargs.get("capture_output") or kwargs.get("stdout") is subprocess.PIPE):
        stdout = stderr = None
    if kwargs.get("check") and code:
        raise subprocess.CalledProcessError(code, cmd, stdout, stderr)
    return subprocess.CompletedProcess(cmd, code, stdout, stderr)


_SHIM = None


def _shim():
    """The one shim of this process: the same text in every test."""
    global _SHIM
    if _SHIM is None:
        import atexit  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        d = tempfile.mkdtemp(prefix="fd")
        atexit.register(shutil.rmtree, d, True)
        _SHIM = os.path.join(d, "dstask")
        # -S: no site import, a third of the interpreter's start-up.
        with open(_SHIM, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\nexec '{sys.executable}' -S "
                     f"'{os.path.abspath(__file__)}' --shim \"$0\" \"$@\"\n")
        os.chmod(_SHIM, 0o755)
    return _SHIM


def install(directory, mode: str = "json", tasks=None, resolved=None):
    """Put an executable `dstask` into `directory` (a symlink to the shared
    shim, plus its sidecar); returns its path."""
    from pathlib import Path  # noqa: PLC0415 — not on the fake's own start-up path
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    shim = directory / "dstask"
    conf = {"mode": mode}
    if tasks is not None:
        conf["tasks"] = str(tasks)
    if resolved is not None:
        conf["resolved"] = str(resolved)
    (directory / "dstask.json").write_text(json.dumps(conf), encoding="utf-8")
    if shim.is_symlink() or shim.exists():
        shim.unlink()
    shim.symlink_to(_shim())
    return shim


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
