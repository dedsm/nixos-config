"""Test fixtures: the acceptance preamble's isolation, `mkhooks` and `mkstore`, in Python.

Every test that runs the CLI, git or any other program goes through a
`Sandbox`: a scratch root with an empty global git config (no signing, no
hooksPath), `GIT_CONFIG_NOSYSTEM`, a throwaway `GNUPGHOME`, its own `HOME` and
XDG directories, and none of the caller's clock or store variables. Nothing
here can reach `~/brain`, the real keyring or the real gpg-agent.

A fast-tier sandbox (any test module named `test_fast_*`) also shadows git,
dstask, git-crypt and gnupg on PATH with stubs that fail, so a fast test sees
the same tool set on a dev machine as in the Nix check, and runs the CLI in
this process (`Sandbox.brain`; `spawn=True` for a test of the process itself).

Speed (see "Writing tests" in docs/brain-skill.md, which every new test
follows, and the meta-tests in test_fast_suite_rules.py that enforce it):
brain.py is compiled once per process, and spawned CLIs, hooks and the
post-commit warm reuse it (`_launcher`, BRAIN_TEST_SELF); `mkstore` builds each
store variant once (a template, in a sandbox of its own) and copies it; gpg
agents are killed only for a sandbox that used gpg. Under `tests/prun.py`
(parallel; `--fast` for the fast tier, or name files) the compiled code, the
templates and the GPG keys are made once per run for every worker
(SHARED_ENV), not once per worker process.
"""

from __future__ import annotations

import atexit
import contextlib
import importlib.util
import io
import json
import marshal
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
BRAIN_PY = SKILL / "brain.py"
TEMPLATES = SKILL / "templates"
# What a test store copies of the templates: not `examples/` (example modules for
# the docs and tests, which `init` and `sync` never put into a store either).
TEMPLATE_IGNORE = shutil.ignore_patterns("examples")


def docs_dir(skill: Path = SKILL) -> Path | None:
    """The repo's docs/: BRAIN_DOCS_DIR when set (the Nix test build copies the
    document in), else five levels above the skill directory in a checkout.
    None when the skill sits too shallow for that (a sandbox's /build/src), so
    a caller sees "no docs" rather than an IndexError at import."""
    env = os.environ.get("BRAIN_DOCS_DIR")
    if env:
        return Path(env)
    return skill.parents[4] / "docs" if len(skill.parents) > 4 else None
PYTHON = sys.executable

# Tools the fast tier must not reach: shadowed on PATH by failing stubs.
FAST_TIER_BLOCKED = ("git", "dstask", "git-crypt", "gpg", "gpg-agent", "gpgconf")

# The fixed store date of every fixture (the preamble's T0).
T0 = "2026-12-01"

# Variables a test must never inherit from the shell that runs it.
CLOCK_VARS = ("BRAIN_TEST", "BRAIN_TODAY", "BRAIN_NOW", "BRAIN_TEST_SEED",
              "BRAIN_TEST_ALLOW_COMMIT")
INHERITED_DROP = CLOCK_VARS + (
    "BRAIN_DIR", "BRAIN_TEMPLATE_DIR", "BRAIN_DSTASK", "BRAIN_GITCRYPT",
    "BRAIN_FETCH_TIMEOUT", "BRAIN_GIT", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
    "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "GIT_AUTHOR_DATE",
    "GIT_COMMITTER_DATE", "GNUPGHOME", "DSTASK_GIT_REPO", "DSTASK_CONTEXT",
    "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME",
    "PYTHONPATH",
    # What would let a locked store's command unlock it by itself (a display
    # for pinentry, a terminal for gpg) or forbid it (run by git): a test
    # decides that with BRAIN_TEST_PINENTRY, never the machine running it.
    "DISPLAY", "WAYLAND_DISPLAY", "GPG_TTY", "GIT_EXEC_PATH", "BRAIN_TEST_PINENTRY",
    # The other test-only switches: a test sets them itself (BRAIN_TEST_SELF:
    # every slow-tier sandbox, see Sandbox).
    "BRAIN_TEST_CLOCK_BUDGET", "BRAIN_TEST_WARM", "BRAIN_TEST_SELF", "BRAIN_TESTS_SHARED",
)

# Set by tests/prun.py: a directory of this run's own (removed with the run's
# scratch directory) where the templates and the launcher are built once for
# every worker process, not once per process. Unset (unittest run directly):
# once per process.
SHARED_ENV = "BRAIN_TESTS_SHARED"


# Programs that start (or are) a gpg-agent: a sandbox that ran one kills its
# agents on close. The CLI reaches gpg only through git-crypt.
GPG_TOOLS = ("gpg", "gpg2", "gpg-agent", "gpgconf", "gpg-connect-agent", "git-crypt")

# Seconds this process has spent on its once-per-process setup (compiling
# brain.py, marshalling it for spawned CLIs, building the template stores).
# That cost lands on whichever test asks first, so tests/prun.py takes it out
# of that test's time before judging its budget.
setup_seconds = 0.0
# The CPU seconds (this process and its waited-for children) of the same setup:
# prun judges a test's budget on its CPU time, less this.
setup_cpu = 0.0


def cpu_seconds() -> float:
    """CPU time so far of this process and of the children it has waited for."""
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


_setup_depth = 0


@contextlib.contextmanager
def _setup_cost():
    """Count the time inside as setup. Only the outermost of nested ones counts
    (a template store compiles brain.py, probes the CLI and builds a variant on
    top of the base store): counting each would subtract the same seconds
    twice and give a test a negative time."""
    global setup_seconds, setup_cpu, _setup_depth
    t0, c0 = time.perf_counter(), cpu_seconds()
    _setup_depth += 1
    try:
        yield
    finally:
        _setup_depth -= 1
        if _setup_depth == 0:
            setup_seconds += time.perf_counter() - t0
            setup_cpu += cpu_seconds() - c0


def _shared_dir() -> Path | None:
    d = os.environ.get(SHARED_ENV)
    return Path(d) if d else None


@contextlib.contextmanager
def _built_once(path: Path):
    """Yields True to the one process of the run that is to build `path` (a
    directory under the shared one), False to every other: they wait on the
    lock until it is built. A build that failed half-way (no `.built` mark)
    is removed and redone by the next process that asks."""
    import fcntl  # noqa: PLC0415 — POSIX only, as the suite is
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{path}.lock", "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (path / ".built").exists():
            yield False
            return
        if path.exists():
            shutil.rmtree(path)
        path.mkdir()
        yield True
        (path / ".built").write_text("", encoding="utf-8")


_CODE = None


def _brain_code():
    """brain.py compiled once per test process: every load_brain() and every
    spawned CLI reuses it instead of recompiling ~15k lines (about half a
    second a time). In a prun run, once per run: the first process marshals
    it into the shared launcher (`_launcher`), the others load that."""
    global _CODE
    if _CODE is None:
        with _setup_cost():
            shared = _shared_dir()
            cached = shared / "launch" / "brain.code" if shared else None
            if cached is not None and (cached.parent / ".built").exists():
                _CODE = marshal.loads(cached.read_bytes())
            else:
                _CODE = compile(BRAIN_PY.read_bytes(), str(BRAIN_PY), "exec",
                                dont_inherit=True)
    return _CODE


def load_brain():
    """A fresh import of brain.py as a module, so its caches (the clock, the
    random source) start empty. Patch os.environ around it, not after."""
    spec = importlib.util.spec_from_file_location("brain_under_test", BRAIN_PY)
    mod = importlib.util.module_from_spec(spec)
    exec(_brain_code(), mod.__dict__)  # noqa: S102 — brain.py itself, compiled once
    return mod


_LAUNCH = None


def _launcher() -> tuple:
    """(launch.py, brain.code): the CLI's code object marshalled once per test
    process (once per run under prun, in the shared directory) and run as
    __main__ with __file__ and argv[0] = brain.py, so a spawned CLI behaves as
    `python brain.py` without compiling it again."""
    global _LAUNCH
    if _LAUNCH is None:
        with _setup_cost():
            shared = _shared_dir()
            if shared is None:
                d = Path(tempfile.mkdtemp(prefix="bl"))
                atexit.register(shutil.rmtree, d, True)
                _write_launcher(d)
            else:
                d = shared / "launch"
                with _built_once(d) as build:
                    if build:
                        _write_launcher(d)
        _LAUNCH = (str(d / "launch.py"), str(d / "brain.code"))
    return _LAUNCH


def self_command() -> str:
    """BRAIN_TEST_SELF for a slow-tier sandbox: the launcher, so the hooks and
    the post-commit warm a test's CLI starts (`_self_command` in brain.py,
    honoured under BRAIN_TEST=1 only) do not compile brain.py again each."""
    return shlex.join([PYTHON, *_launcher(), str(BRAIN_PY)])


def _write_launcher(d: Path) -> None:
    (d / "brain.code").write_bytes(marshal.dumps(_brain_code()))
    (d / "launch.py").write_text(
        "def _run():\n"
        "    import marshal, sys\n"
        "    with open(sys.argv[1], 'rb') as f:\n"
        "        code = marshal.load(f)\n"
        "    sys.argv = sys.argv[2:]\n"
        "    g = sys.modules['__main__'].__dict__\n"
        "    for k in [k for k in g if k not in ('__name__', '__builtins__')]:\n"
        "        del g[k]\n"
        "    g['__file__'] = sys.argv[0]\n"
        "    exec(code, g)\n"
        "_run()\n", encoding="utf-8")


def tree_bytes(root: Path, skip=(".git",)) -> dict:
    """{relative path: bytes} of every file under `root` (`.git` left out):
    a refusal test compares it before and after to show nothing changed."""
    out = {}
    for p in sorted(Path(root).rglob("*")):
        relp = p.relative_to(root)
        if relp.parts and relp.parts[0] in skip:
            continue
        if p.is_file():
            out[str(relp)] = p.read_bytes()
    return out


SCHEMAS = SKILL / "schemas"
GOLDEN = HERE / "golden"
_SCHEMA_CACHE: dict = {}


def schema(name: str) -> dict:
    """The JSON Schema of a contract, named "brain.day", "brain.day/1" or
    "brain.day.v1.json" (major 1 when the name gives none)."""
    if name.endswith(".json"):
        fname = name
    else:
        base, _, major = name.partition("/")
        fname = f"{base}.v{major or 1}.json"
    if fname not in _SCHEMA_CACHE:
        _SCHEMA_CACHE[fname] = json.loads((SCHEMAS / fname).read_text(encoding="utf-8"))
    return _SCHEMA_CACHE[fname]


def contract_errors(doc) -> list:
    """Every way `doc` breaks the schema its own `schema` field names
    ("<name>/<major>", tests/schemacheck.py); [] for a document that names no
    contract (the notify state's integer `schema`, a list, a scalar). A
    contract with no schema file is an error, never a pass."""
    import schemacheck  # noqa: PLC0415 — beside this module
    name = doc.get("schema") if isinstance(doc, dict) else None
    if not isinstance(name, str):
        return []
    try:
        sch = schema(name)
    except FileNotFoundError:
        return [f"$.schema: {name!r} has no schema file under schemas/"]
    return schemacheck.check(doc, sch)


def check_contract_output(args, stdout: str) -> None:
    """Every JSON document a test's CLI call prints with `--json` is checked
    against its contract's schema (`contract_errors`), whatever the test then
    asserts: a test cannot read a document that breaks its contract."""
    if "--json" not in map(str, args) or not stdout.strip():
        return
    try:
        doc = json.loads(stdout)
    except ValueError:
        return                      # not a document (a refusal's text): the test's to judge
    errors = contract_errors(doc)
    if errors:
        raise AssertionError(f"brain {' '.join(map(str, args))}: the output breaks "
                             f"{doc.get('schema')}:\n  " + "\n  ".join(errors[:20]))


def golden_norm(doc, stores=(), templates: bool = False) -> dict:
    """`doc` as a golden document holds it: every path of `stores` written
    `<store>` (resolved and as given), the templates directory `<templates>`
    with `templates`, and a top-level `generated_at` as `<generated_at>`."""
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    subs = {}
    for store in stores:
        for s in {str(Path(store).resolve()), str(store)}:
            subs[s] = "<store>"
    if templates:
        for s in {str(TEMPLATES.resolve()), str(TEMPLATES)}:
            subs[s] = "<templates>"
    for s in sorted(subs, key=len, reverse=True):
        text = text.replace(s, subs[s])
    norm = json.loads(text)
    if isinstance(norm, dict) and "generated_at" in norm:
        norm["generated_at"] = "<generated_at>"
    return norm


def assert_golden(case: unittest.TestCase, name: str, doc, *, stores=(),
                  templates: bool = False, normalise=None) -> None:
    """`doc` (after `golden_norm`, then `normalise(norm)` when given) equals
    tests/golden/<name>; BRAIN_UPDATE_GOLDEN=1 rewrites the file first."""
    norm = golden_norm(doc, stores, templates)
    if normalise is not None:
        norm = normalise(norm)
    path = GOLDEN / name
    if os.environ.get("BRAIN_UPDATE_GOLDEN") == "1":
        path.write_text(json.dumps(norm, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    case.assertTrue(path.exists(), f"{path}: missing (BRAIN_UPDATE_GOLDEN=1 writes it)")
    case.assertEqual(json.loads(path.read_text(encoding="utf-8")), norm, name)


def git_dates(date: str, time: str = "09:00:00", tz: str = "+01:00") -> dict:
    """Fixed author and committer dates for one commit."""
    stamp = f"{date}T{time}{tz}"
    return {"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}


def tclock(date: str) -> dict:
    """The preamble's `tclock`: a fixed test clock, commits allowed (fixtures only)."""
    return {"BRAIN_TEST": "1", "BRAIN_TEST_ALLOW_COMMIT": "1", "BRAIN_TODAY": date}


# Per-process caches: the `has_hooks`/`has_crypt` probes, and one built store
# per (tier, plain, variant) that `mkstore` copies.
_PROBES: dict = {}
_TEMPLATES: dict = {}
# The GPG keyring template (`Sandbox.gpg_keys`): (sandbox, {name: fingerprint}).
_GPG_TEMPLATE: list = []


def _variant_series() -> list:
    """The `series` variant (the 1:1 and review gate tests): the people, an area
    and a plain resource in one commit, then, separately (N2), a neutral series
    with Pat, one held meeting with an open and a closed topic, your own
    evidence page (two lines) and your own review. [(date, message, {path: text})]."""
    from workload import fm  # noqa: PLC0415 — workload imports this module
    sid = "n-0000a1"
    people = {
        "resources/pat-doe.md": fm("pat-doe", "resource", "active", tags=["person"]),
        "resources/sam-roe.md": fm("sam-roe", "resource", "active", tags=["person"]),
        "resources/notes.md": fm("Notes", "resource", "active"),
        "areas/example-area.md": fm("Example area", "area", "active"),
    }
    pages = {
        f"resources/{sid}.md": fm("1:1 with Pat", "resource", "active", created="2026-12-01",
                                  extra='with:\n  - "[[pat-doe]]"\ncadence: 1w\n',
                                  tags=["series"]),
        f"resources/{sid}/2026-12-02-{sid}.md": (
            fm("1:1 with Pat — 2026-12-02", "resource", "done", created="2026-12-02",
               extra=f'parent: "[[{sid}]]"\n', tags=["event"])
            + "\n## Topics\n- [ ] carry me\n- [x] covered\n"),
        "resources/evidence-self.md": (
            fm("Evidence", "resource", "active", created="2026-12-01", tags=["evidence"])
            + "\n## Evidence\n\n- 2026-11-20 — first\n- 2026-11-10 — older\n"),
        "resources/review-example.md": (
            fm("Review", "resource", "planned", created="2026-12-01", due="2027-01-08",
               tags=["perf-review"]) + "\n## Evidence\n\n## Outcome\n"),
    }
    return [("2026-12-02", "areas: 1 file; resources: 3 files", people),
            ("2026-12-02", "resources: 4 files", pages)]


def _variant_full() -> list:
    """The `full` seed profile (workload.py), committed group by group through
    the real gate: the work chain with milestones, people, a 1:1 series with one
    held meeting, a review, evidence and an inbox. The writers' tests (`do`,
    capture) start from it. [(date, message, {path: text})]"""
    from workload import profile_groups  # noqa: PLC0415 — workload imports this module
    brain = load_brain()
    return [("2026-12-02", brain._commit_message(sorted(group), False), group)
            for group in profile_groups("full")]


# name -> the commits a store variant adds on top of the base store.
VARIANTS = {"series": _variant_series, "full": _variant_full}


class _InprocSubprocess:
    """The `subprocess` module as an in-process CLI call sees it when the
    sandbox registers programs in `Sandbox.inproc`: `run` of such a program
    calls its function (a CompletedProcess, or None to run it for real),
    everything else is the real module. brain.py's `_run` is unchanged around
    it: the same timeouts, results and refusals."""

    def __init__(self, fakes: dict):
        self._fakes = fakes

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def run(self, cmd, **kwargs):
        fake = self._fakes.get(str(cmd[0])) if cmd else None
        result = fake(list(cmd), kwargs) if fake is not None else None
        return result if result is not None else subprocess.run(cmd, **kwargs)


def _template(name: str, fast: bool, build):
    """The sandbox (its `root` and `gnupghome`) holding the template `name`,
    which `build(sandbox)` builds into it. Once per process; under prun once
    per run: in the shared directory, by the first process that asks, while
    the others wait for it (`_built_once`). Per process all the same when the
    shared path would put gpg-agent's socket past the platform's limit."""
    shared = _shared_dir()
    root = shared / "t" / name if shared else None
    if root is None or len(str(root / "g" / _LONGEST_SOCKET)) >= SOCKET_PATH_MAX:
        tsb = Sandbox(fast=fast)
        atexit.register(tsb.close)
        build(tsb)
        return tsb
    with _built_once(root) as first:
        if first:
            build(Sandbox(fast=fast, root=root))
    return types.SimpleNamespace(root=root, gnupghome=root / "g")


class Sandbox:
    """One isolated scratch environment. `env` is the base environment every
    subprocess gets; pass `extra` to add to it and `unset` to drop names.
    `fast` puts failing stubs for FAST_TIER_BLOCKED first on PATH and runs the
    CLI in this process. `used_gpg` is set by whatever here ran a GPG_TOOLS
    program (or by a test that made the CLI run one): only then does `close`
    kill the sandbox's gpg-agent."""

    def __init__(self, fast: bool = False, root: Path | None = None):
        self.fast = fast
        self.used_gpg = False
        # {program path: run(cmd, kwargs)}: what an in-process CLI call runs in
        # this process instead of spawning that program (`_InprocSubprocess`).
        self.inproc: dict = {}
        if root is None:
            self.root = Path(tempfile.mkdtemp(prefix="bt"))
        else:                       # a shared template's (`_template`), made empty
            self.root = root
            root.mkdir(parents=True, exist_ok=True)
        self.home = self.root / "home"
        self.home.mkdir()
        self.gnupghome = _short_gnupghome(self.root)
        gitconfig = self.root / "gitconfig"
        gitconfig.write_text("", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in INHERITED_DROP}
        env.update({
            "HOME": str(self.home),
            "GIT_CONFIG_GLOBAL": str(gitconfig),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GNUPGHOME": str(self.gnupghome),
            "BRAIN_TEMPLATE_DIR": str(TEMPLATES),
            "XDG_STATE_HOME": str(self.root / "state"),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "BRAIN_DIR": str(self.root / "no-store"),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        if fast:
            blocked = self.root / "fast-tier-bin"
            blocked.mkdir()
            for name in FAST_TIER_BLOCKED:
                stub = blocked / name
                stub.write_text(f"#!/bin/sh\necho '{name}: not available in the fast test "
                                "tier' >&2\nexit 127\n", encoding="utf-8")
                stub.chmod(0o755)
            env["PATH"] = f"{blocked}{os.pathsep}{env.get('PATH', '')}"
        else:
            env["BRAIN_TEST_SELF"] = self_command()
        self.env = env

    # -- processes ----------------------------------------------------------

    def environ(self, extra: dict | None = None, unset=()) -> dict:
        env = dict(self.env)
        env.update(extra or {})
        for name in unset:
            env.pop(name, None)
        return env

    def brain(self, *args, extra: dict | None = None, unset=(), input_text: str | None = None,
              cwd: str | Path | None = None, timeout: float = 60,
              spawn: bool | None = None, setup=None) -> subprocess.CompletedProcess:
        """The CLI with `args`. A fast-tier sandbox runs it in this process
        (same argv, environment, cwd, stdin, exit code, stdout and stderr);
        `spawn=True` forces a real process (a test of the interpreter, of
        PYTHONPATH, of signals), as does BRAIN_TEST_SPAWN=1 for a whole run.
        The slow tier spawns, unless `setup(module)` is given: it runs in
        this process, with `setup` patching the fresh module first (a fault
        injected where no input can reach, such as an internal error).
        With `--json` in `args`, the printed document is checked against its
        contract's schema (`check_contract_output`) before it is returned."""
        if setup is not None:
            if spawn:
                raise ValueError("setup= patches this process: it cannot spawn")
            spawn = False
        elif spawn is None:
            spawn = not self.fast or bool(os.environ.get("BRAIN_TEST_SPAWN"))
        if not spawn:
            r = self._brain_inproc(args, extra, unset, input_text, cwd, setup)
        else:
            r = self.run([PYTHON, *_launcher(), str(BRAIN_PY), *args], extra=extra, unset=unset,
                         input_text=input_text, cwd=cwd, timeout=timeout)
        check_contract_output(args, r.stdout)
        return r

    def _brain_inproc(self, args, extra, unset, input_text, cwd,
                      setup=None) -> subprocess.CompletedProcess:
        """`python brain.py ARGS` in this process: a fresh module under the
        sandbox's environment, stdin from `input_text`, an uncaught exception
        printed and exit 1 as the interpreter would."""
        from unittest import mock  # noqa: PLC0415
        argv = [str(BRAIN_PY), *map(str, args)]
        out, err = io.StringIO(), io.StringIO()
        old_cwd = os.getcwd()
        env = self.environ(extra, unset)
        # A process reads TZ at start; here the zone must follow the variable.
        retz = env.get("TZ") != os.environ.get("TZ") and hasattr(time, "tzset")
        code = 0
        try:
            os.chdir(cwd or self.root)
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(sys, "stdin", io.StringIO(input_text or "")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                if retz:
                    time.tzset()
                try:
                    mod = load_brain()
                    if self.inproc:
                        mod.subprocess = _InprocSubprocess(self.inproc)
                    if setup is not None:
                        setup(mod)
                    code = mod.main()
                except SystemExit as e:
                    if e.code is None or isinstance(e.code, int):
                        code = e.code or 0
                    else:
                        err.write(f"{e.code}\n")
                        code = 1
                except Exception:  # noqa: BLE001 — what the interpreter does with it
                    import traceback  # noqa: PLC0415
                    traceback.print_exc(file=err)
                    code = 1
        finally:
            os.chdir(old_cwd)
            if retz:
                time.tzset()
        return subprocess.CompletedProcess(argv, code or 0, out.getvalue(), err.getvalue())

    def run(self, argv, *, extra: dict | None = None, unset=(), input_text: str | None = None,
            cwd: str | Path | None = None, timeout: float = 60, check: bool = False,
            text: bool = True) -> subprocess.CompletedProcess:
        """Any program, in the sandbox's environment (the only way a test
        spawns one: test_fast_suite_rules enforces it). `check` raises with
        the program's stderr on a non-zero exit."""
        argv = [str(a) for a in argv]
        if os.path.basename(argv[0]) in GPG_TOOLS:
            self.used_gpg = True
        r = subprocess.run(argv, input=input_text, capture_output=True, text=text,
                           timeout=timeout, env=self.environ(extra, unset),
                           cwd=cwd or self.root)
        if check and r.returncode != 0:
            raise AssertionError(f"{' '.join(argv)} failed ({r.returncode}):\n"
                                 f"{r.stdout}{r.stderr}")
        return r

    def popen(self, argv, *, extra: dict | None = None, **kw) -> subprocess.Popen:
        """A program started in the sandbox's environment without waiting
        (concurrency tests); the caller waits on it."""
        argv = [str(a) for a in argv]
        if os.path.basename(argv[0]) in GPG_TOOLS:
            self.used_gpg = True
        kw.setdefault("cwd", self.root)
        return subprocess.Popen(argv, env=self.environ(extra), **kw)

    def shell(self, script: str, *, cwd: str | Path | None = None, extra: dict | None = None,
              timeout: float = 120) -> subprocess.CompletedProcess:
        """`script` in a POSIX shell with the sandbox's environment and a `brain` on
        PATH that runs this checkout's CLI (a shim of constant content, so the
        platform's executable scan costs once): how a test runs the commands a
        shipped manual gives, as written."""
        shim_dir = self.root / "shim-bin"
        if not shim_dir.is_dir():
            shim_dir.mkdir()
            shim = shim_dir / "brain"
            shim.write_text('#!/bin/sh\nexec "$BRAIN_TEST_PYTHON" "$BRAIN_TEST_PY" "$@"\n',
                            encoding="utf-8")
            shim.chmod(0o755)
        env = {"PATH": f"{shim_dir}{os.pathsep}{self.env.get('PATH', '')}",
               "BRAIN_TEST_PYTHON": PYTHON, "BRAIN_TEST_PY": str(BRAIN_PY), **(extra or {})}
        return self.run(["sh", "-c", script], extra=env, cwd=cwd, timeout=timeout)

    def brain_argv(self, *args) -> list:
        """The argv of a spawned CLI (for `popen`)."""
        return [PYTHON, *_launcher(), str(BRAIN_PY), *map(str, args)]

    def git(self, store: Path, *args, extra: dict | None = None,
            check: bool = True) -> subprocess.CompletedProcess:
        r = self.run(["git", "-C", store, *args], extra=extra)
        if check and r.returncode != 0:
            raise AssertionError(f"git {' '.join(map(str, args))} failed:\n{r.stderr}")
        return r

    def empty_repo(self, path: Path, bare: bool = False) -> Path:
        """A new, empty repository on `main`, for a test of what has no store
        yet (a remote, a root commit). A store comes from `mkstore`, never
        from here."""
        self.run(["git", "init", "-q", *(["--bare"] if bare else []), "-b", "main", path],
                 check=True)
        if not bare:
            self.git(path, "config", "user.email", "t@example.invalid")
            self.git(path, "config", "user.name", "t")
        return path

    # -- the preamble's helpers --------------------------------------------

    def _probe(self, verb: str) -> bool:
        key = (self.fast, verb)
        if key not in _PROBES:
            _PROBES[key] = self.brain(verb, "-h").returncode == 0
        return _PROBES[key]

    def has_hooks(self) -> bool:      # true once `brain hooks` exists (WP2)
        return self._probe("hooks")

    def has_crypt(self) -> bool:      # true once `brain encrypt` exists (WP8)
        return self._probe("encrypt")

    def mkhooks(self, store: Path) -> None:
        """The hooks exactly as the activation installs them. Before WP2 there
        is no installer and no test needs a hook."""
        if self.has_hooks():
            r = self.brain("hooks", "--install", extra={"BRAIN_DIR": str(store)})
            if r.returncode != 0:
                raise AssertionError(f"brain hooks --install failed:\n{r.stderr}")

    def mkstore(self, name: str, plain: bool = False, variant: str | None = None) -> Path:
        """A stamped store with one commit at T0 and the hooks. Encrypted once
        `brain encrypt` exists, unless `plain`; before that `plain` is ignored.
        `variant` names an entry of VARIANTS: that store plus the commits the
        variant adds (through the real gate), built once per process too.

        Built once per process and variant, or once per run under prun
        (`_template`; `_build_store`, in a sandbox of its own, so key
        generation and git-crypt setup happen once) and copied here: the copy
        differs from a fresh build only in the absolute paths git's config
        names, which are rewritten to the copy's."""
        if variant is not None and variant not in VARIANTS:
            raise ValueError(f"unknown store variant {variant!r} (add it to VARIANTS)")
        key = (self.fast, bool(plain) and self.has_crypt(), variant)
        if key not in _TEMPLATES:
            with _setup_cost():
                tname = (f"store-{'f' if key[0] else 's'}{'p' if key[1] else 'e'}-"
                         f"{variant or 'base'}")
                _TEMPLATES[key] = _template(
                    tname, self.fast, lambda tsb: tsb._build_store("tpl", plain, variant))
        tsb = _TEMPLATES[key]
        built = tsb.root / "tpl"
        store = self.root / name
        if store.exists():
            shutil.rmtree(store)
        shutil.copytree(built, store, symlinks=True)
        cfg = store / ".git" / "config"
        text = cfg.read_text(encoding="utf-8")
        olds = sorted({str(built.resolve()), str(built)}, key=len, reverse=True)
        text = re.sub("|".join(map(re.escape, olds)), lambda _: str(store.resolve()), text)
        cfg.write_text(text, encoding="utf-8")
        if (tsb.root / "keys" / "tpl.key").is_file():
            (self.root / "keys").mkdir(exist_ok=True)
            shutil.copy2(tsb.root / "keys" / "tpl.key", self.root / "keys" / f"{name}.key")
        # The copy's files have new inodes and ctimes; the template's config
        # (`_build_store`) makes git compare only the whole-second mtime and the
        # size, which copy2 kept, so git does not re-run the clean filter (a
        # git-crypt process) on every tracked file of every copy.
        return store

    def _build_store(self, name: str, plain: bool = False, variant: str | None = None) -> Path:
        """mkstore's store, built from scratch, as the acceptance preamble's
        `mkstore` builds it. Encrypted (once `brain encrypt` exists): `brain
        init --no-gpg` (templates, fixed files, git, git-crypt, the filter by
        absolute path, stamp, hooks), its symmetric key exported to
        keys/<name>.key, and the root commit with a generated message through
        the gate (but not the post-commit hook: no detached `activity --warm`
        outlives the build). `plain`: a never-encrypted, v19-like repository
        (templates, git, a v19 stamp, no hooks), on which every writer refuses.
        Then the variant's commits, through the gate."""
        store = self.root / name
        env = {"BRAIN_DIR": str(store), **tclock(T0)}
        commit_hooks = self.root / "build-hooks"
        commit_hooks.mkdir()
        if self.has_crypt() and not plain:
            self.used_gpg = True
            self._ok(self.brain("init", store, "--no-gpg", extra=env))
            keys = self.root / "keys"
            keys.mkdir(exist_ok=True)
            gc = self.env.get("BRAIN_GITCRYPT") or shutil.which("git-crypt",
                                                                path=self.env.get("PATH"))
            self.run([gc or "git-crypt", "export-key", keys / f"{name}.key"], cwd=store,
                     extra=env, check=True)
        else:
            shutil.copytree(TEMPLATES, store, ignore=TEMPLATE_IGNORE)
            self.git(store, "init", "-q", "-b", "main")
            if self.has_crypt():
                (store / ".brain-version").write_text("19\n", encoding="utf-8")
            else:
                self.mkhooks(store)
                self._ok(self.brain("normalize", extra=env))
                self._ok(self.brain("version", "--stamp", extra=env))
        self.git(store, "config", "user.email", "t@example.invalid")
        self.git(store, "config", "user.name", "t")
        self.git(store, "add", "-A")
        hooks = store / ".git" / "hooks"
        for f in hooks.iterdir() if hooks.is_dir() else ():
            if f.name != "post-commit":
                shutil.copy2(f, commit_hooks / f.name)
        version = (store / ".brain-version").read_text(encoding="utf-8").strip()
        self.git(store, "-c", f"core.hooksPath={commit_hooks}", "commit", "-qm",
                 f"brain sync: stamp v{version}", extra={**env, **git_dates(T0)})
        for date, message, files in (VARIANTS[variant]() if variant else ()):
            for relp, text in files.items():
                (store / relp).parent.mkdir(parents=True, exist_ok=True)
                (store / relp).write_text(text, encoding="utf-8")
            self.git(store, "add", "--", *files)
            self.git(store, "-c", f"core.hooksPath={commit_hooks}", "commit", "-qm", message,
                     extra={"BRAIN_DIR": str(store), **tclock(date), **git_dates(date)})
        # Test stores only: git compares the whole-second mtime and the size of
        # a working file, not its inode or ctime, so a copy of this store
        # (`mkstore`) is as clean to git as the store itself. Every tracked
        # file gets one fixed, old mtime, which no write in a test can match,
        # and the index learns it (one filter run per file, once per process).
        self.git(store, "config", "core.checkStat", "minimal")
        self.git(store, "config", "core.trustctime", "false")
        old = 1_700_000_000
        for relp in self.git(store, "ls-files", "-z").stdout.split("\0"):
            if relp and (store / relp).is_file() and not (store / relp).is_symlink():
                os.utime(store / relp, (old, old))
        self.git(store, "update-index", "-q", "--refresh", check=False)
        return store

    def gpg_keys(self) -> dict:
        """Throwaway GPG keys in this sandbox's GNUPGHOME, generated once per
        process, or once per run under prun (`_template`, in a sandbox of
        their own), and copied here; never the real keyring. {name: fingerprint}:
          main      primary (certify+sign) with an encryption subkey
          main-sign a signing-only subkey of main (a card's `user.signingkey`)
          noenc     a sign-only key with no encryption subkey
          dup-a, dup-b  two keys that share the user id dup@example.invalid"""
        if not _GPG_TEMPLATE:
            with _setup_cost():
                def build(tsb):
                    tsb.used_gpg = True
                    gpg = shutil.which("gpg", path=tsb.env.get("PATH")) or "gpg"
                    quick = [gpg, "--batch", "--pinentry-mode", "loopback", "--passphrase", ""]

                    def fpr(uid, sub=False):
                        out = tsb.run([gpg, "--batch", "--with-colons", "--list-keys", uid],
                                      check=True).stdout.splitlines()
                        recs = [ln.split(":") for ln in out]
                        if sub:
                            last = None
                            for i, f in enumerate(recs):
                                if f[0] == "sub" and "s" in f[11]:
                                    last = recs[i + 1][9]
                            return last
                        return next(f[9] for f in recs if f[0] == "fpr")
                    tsb.run([*quick, "--quick-gen-key", "Main <main@example.invalid>", "ed25519",
                             "cert,sign", "never"], check=True)
                    keys = {"main": fpr("main@example.invalid")}
                    tsb.run([*quick, "--quick-add-key", keys["main"], "cv25519", "encr", "never"],
                            check=True)
                    tsb.run([*quick, "--quick-add-key", keys["main"], "ed25519", "sign", "never"],
                            check=True)
                    keys["main-sign"] = fpr("main@example.invalid", sub=True)
                    tsb.run([*quick, "--quick-gen-key", "Noenc <noenc@example.invalid>", "ed25519",
                             "cert,sign", "never"], check=True)
                    keys["noenc"] = fpr("noenc@example.invalid")
                    for n in ("a", "b"):
                        tsb.run([*quick, "--quick-gen-key", f"Dup {n} <dup@example.invalid>",
                                 "default", "default", "never"], check=True)
                    recs = [ln.split(":") for ln in tsb.run(
                        [gpg, "--batch", "--with-colons", "--list-keys", "dup@example.invalid"],
                        check=True).stdout.splitlines()]
                    prim = [recs[i + 1][9] for i, f in enumerate(recs)
                            if f[0] == "pub" and recs[i + 1][0] == "fpr"]
                    keys["dup-a"], keys["dup-b"] = prim
                    gpgconf = shutil.which("gpgconf", path=tsb.env.get("PATH"))
                    if gpgconf:
                        tsb.run([gpgconf, "--kill", "all"])
                    (tsb.root / "keys.json").write_text(json.dumps(keys), encoding="utf-8")
                tsb = _template(f"gpg-{'f' if self.fast else 's'}", self.fast, build)
                keys = json.loads((tsb.root / "keys.json").read_text(encoding="utf-8"))
                _GPG_TEMPLATE.append((tsb, keys))
        tsb, keys = _GPG_TEMPLATE[0]
        self.used_gpg = True
        shutil.rmtree(self.gnupghome)
        shutil.copytree(tsb.gnupghome, self.gnupghome,
                        ignore=shutil.ignore_patterns("S.*", "*.lock", ".#*"))
        self.gnupghome.chmod(0o700)
        return dict(keys)

    @staticmethod
    def _ok(r: subprocess.CompletedProcess) -> None:
        if r.returncode != 0:
            raise AssertionError(f"{r.args} failed ({r.returncode}):\n{r.stdout}{r.stderr}")

    # -- teardown ------------------------------------------------------------

    def close(self) -> None:
        gpgconf = None
        if self.used_gpg and not self.fast:
            gpgconf = shutil.which("gpgconf", path=self.env.get("PATH"))
        if gpgconf:
            subprocess.run([gpgconf, "--kill", "all"], env=self.environ(),
                           capture_output=True, timeout=30)
        shutil.rmtree(self.root, ignore_errors=True)
        if not self.gnupghome.is_relative_to(self.root):
            shutil.rmtree(self.gnupghome.parent, ignore_errors=True)


# gpg-agent's socket (`<GNUPGHOME>/S.gpg-agent.browser`, the longest name it
# makes) must fit the platform's limit for a socket path: 104 bytes on macOS,
# 108 on Linux.
SOCKET_PATH_MAX = 104
_LONGEST_SOCKET = "S.gpg-agent.browser"


def _short_gnupghome(root: Path) -> Path:
    """The sandbox's GNUPGHOME: `<root>/g` when the agent's sockets fit there,
    else a directory of its own under a short base (`/tmp`), which `close`
    removes. Fails (never skips) when even that is too long."""
    home = root / "g"
    if len(str(home / _LONGEST_SOCKET)) >= SOCKET_PATH_MAX:
        base = "/tmp" if os.path.isdir("/tmp") else None
        home = Path(tempfile.mkdtemp(prefix="bg", dir=base)) / "g"
        if len(str(home / _LONGEST_SOCKET)) >= SOCKET_PATH_MAX:
            raise AssertionError(f"no short directory for GNUPGHOME: {home} is too long for "
                                 f"gpg-agent's socket")
    home.mkdir(mode=0o700)
    return home


def budget(seconds: float, why: str):
    """Declare a test's own time budget, above its tier's (fast 0.2 s, slow
    1 s), with the reason it needs more: tests/prun.py reports a test over its
    budget, and fails the run with --strict-budget. On a class, it is the
    budget of each of its tests (a test's own decorator wins)."""
    if not why.strip():
        raise ValueError("budget() needs the reason the test is slower than its tier")

    def mark(fn):
        fn.brain_budget = (float(seconds), why)
        return fn
    return mark


def is_fast_tier(case: unittest.TestCase) -> bool:
    return type(case).__module__.rsplit(".", 1)[-1].startswith("test_fast_")


# G6's refusal, as the CLI and the commit-msg hook print it.
G6_REFUSAL = "commit messages are generated: run `brain commit` without -m"


class SandboxCase(unittest.TestCase):
    """A TestCase with a fresh Sandbox per test, a fast-tier one in `test_fast_*`."""

    def setUp(self):
        self.sb = Sandbox(fast=is_fast_tier(self))
        self.addCleanup(self.sb.close)

    def assertG6Refused(self, r: subprocess.CompletedProcess) -> None:
        """`r` (a `brain commit -m` or a `git commit`) was refused by G6. The
        one place a test may pass a free-text message (test_fast_suite_rules)."""
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(G6_REFUSAL, r.stderr)


def quiet(stderr: str) -> str:
    """stderr without the test clock's once-per-run "clock overridden" line."""
    return "".join(ln for ln in stderr.splitlines(keepends=True) if "clock overridden" not in ln)


_PARSED: dict = {}
_CALLS: dict = {}


def parsed(path: Path):
    """The module at `path` as an AST, parsed once per process (the suite's
    meta-tests scan every test module several times)."""
    import ast  # noqa: PLC0415
    if path not in _PARSED:
        _PARSED[path] = ast.parse(path.read_text(encoding="utf-8"))
    return _PARSED[path]


def calls_by_function(path: Path, predicate) -> list:
    """(innermost enclosing function name, line) of every call in `path` for
    which `predicate(ast.Call)` is true; "<module>" outside any function."""
    import ast  # noqa: PLC0415
    if path not in _CALLS:
        every = []

        class Visitor(ast.NodeVisitor):
            stack = ["<module>"]

            def visit_FunctionDef(self, node):
                self.stack.append(node.name)
                self.generic_visit(node)
                self.stack.pop()

            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_Call(self, node):
                every.append((self.stack[-1], node))
                self.generic_visit(node)

        Visitor().visit(parsed(path))
        _CALLS[path] = every
    return [(func, node.lineno) for func, node in _CALLS[path] if predicate(node)]


def require_tools(*names: str) -> dict:
    """Paths of tools the slow tier needs. A missing one FAILS the test: the
    slow tier runs where they are provided (checks.<system>.brain)."""
    found = {}
    missing = []
    for n in names:
        p = shutil.which(n)
        if p:
            found[n] = p
        else:
            missing.append(n)
    if missing:
        raise AssertionError("slow tests need these on PATH: " + ", ".join(missing))
    return found
