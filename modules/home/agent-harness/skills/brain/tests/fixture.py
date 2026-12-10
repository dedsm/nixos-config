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
brain.py is compiled once per process; `mkstore` builds each store variant
once per process (a template, in a sandbox of its own) and copies it; gpg
agents are killed only for a sandbox that used gpg. Run the suite with
`tests/prun.py` (parallel; `--fast` for the fast tier, or name files).
"""

from __future__ import annotations

import atexit
import contextlib
import importlib.util
import io
import marshal
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
BRAIN_PY = SKILL / "brain.py"
TEMPLATES = SKILL / "templates"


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
)


# Programs that start (or are) a gpg-agent: a sandbox that ran one kills its
# agents on close. The CLI reaches gpg only through git-crypt.
GPG_TOOLS = ("gpg", "gpg2", "gpg-agent", "gpgconf", "gpg-connect-agent", "git-crypt")

# Seconds this process has spent on its once-per-process setup (compiling
# brain.py, marshalling it for spawned CLIs, building the template stores).
# That cost lands on whichever test asks first, so tests/prun.py takes it out
# of that test's time before judging its budget.
setup_seconds = 0.0


@contextlib.contextmanager
def _setup_cost():
    global setup_seconds
    t0 = time.perf_counter()
    try:
        yield
    finally:
        setup_seconds += time.perf_counter() - t0


_CODE = None


def _brain_code():
    """brain.py compiled once per test process: every load_brain() and every
    spawned CLI reuses it instead of recompiling ~10k lines (40 ms a time)."""
    global _CODE
    if _CODE is None:
        with _setup_cost():
            _CODE = compile(BRAIN_PY.read_bytes(), str(BRAIN_PY), "exec", dont_inherit=True)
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
    process and run as __main__ with __file__ and argv[0] = brain.py, so a
    spawned CLI behaves as `python brain.py` without compiling it again."""
    global _LAUNCH
    if _LAUNCH is None:
        code = _brain_code()
        d = Path(tempfile.mkdtemp(prefix="bl"))
        atexit.register(shutil.rmtree, d, True)
        (d / "brain.code").write_bytes(marshal.dumps(code))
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
        _LAUNCH = (str(d / "launch.py"), str(d / "brain.code"))
    return _LAUNCH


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


# name -> the commits a store variant adds on top of the base store.
VARIANTS = {"series": _variant_series}


class Sandbox:
    """One isolated scratch environment. `env` is the base environment every
    subprocess gets; pass `extra` to add to it and `unset` to drop names.
    `fast` puts failing stubs for FAST_TIER_BLOCKED first on PATH and runs the
    CLI in this process. `used_gpg` is set by whatever here ran a GPG_TOOLS
    program (or by a test that made the CLI run one): only then does `close`
    kill the sandbox's gpg-agent."""

    def __init__(self, fast: bool = False):
        self.fast = fast
        self.used_gpg = False
        # Short root: gpg-agent's socket path must stay under the platform
        # limit (104 bytes on macOS), and GNUPGHOME lives directly under it.
        self.root = Path(tempfile.mkdtemp(prefix="bt"))
        self.home = self.root / "home"
        self.home.mkdir()
        self.gnupghome = self.root / "g"
        self.gnupghome.mkdir(mode=0o700)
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
        injected where no input can reach, such as an internal error)."""
        if setup is not None:
            if spawn:
                raise ValueError("setup= patches this process: it cannot spawn")
            spawn = False
        elif spawn is None:
            spawn = not self.fast or bool(os.environ.get("BRAIN_TEST_SPAWN"))
        if not spawn:
            return self._brain_inproc(args, extra, unset, input_text, cwd, setup)
        return self.run([PYTHON, *_launcher(), str(BRAIN_PY), *args], extra=extra, unset=unset,
                        input_text=input_text, cwd=cwd, timeout=timeout)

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

        Built once per process and variant (`_build_store`, in a sandbox of its
        own, so key generation and git-crypt setup happen once) and copied
        here: the copy differs from a fresh build only in the absolute paths
        git's config names, which are rewritten to the copy's."""
        if variant is not None and variant not in VARIANTS:
            raise ValueError(f"unknown store variant {variant!r} (add it to VARIANTS)")
        key = (self.fast, bool(plain) and self.has_crypt(), variant)
        if key not in _TEMPLATES:
            with _setup_cost():
                tsb = Sandbox(fast=self.fast)
                atexit.register(tsb.close)
                _TEMPLATES[key] = (tsb, tsb._build_store("tpl", plain, variant))
        tsb, built = _TEMPLATES[key]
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
        # The copy's files have new inodes and ctimes: refresh the index so git
        # sees the tree exactly as it sees a fresh build's.
        self.git(store, "update-index", "-q", "--refresh", check=False)
        return store

    def _build_store(self, name: str, plain: bool = False, variant: str | None = None) -> Path:
        """mkstore's store, built from scratch: the templates, git, the hooks,
        the stamp, one commit at T0 (whose gate runs, but whose post-commit
        hook does not: no detached `activity --warm` outlives the build), then
        the variant's commits the same way."""
        store = self.root / name
        shutil.copytree(TEMPLATES, store)
        self.git(store, "init", "-q", "-b", "main")
        self.git(store, "config", "user.email", "t@example.invalid")
        self.git(store, "config", "user.name", "t")
        self.mkhooks(store)
        env = {"BRAIN_DIR": str(store), **tclock(T0)}
        if self.has_crypt():
            if plain:
                (store / "brain.toml").write_text("[encrypt]\npaths = []\n", encoding="utf-8")
            else:
                keys = self.root / "keys"
                keys.mkdir(exist_ok=True)
                self.used_gpg = True
                self._ok(self.brain("encrypt", "--init", "--no-gpg", extra=env))
                gc = self.env.get("BRAIN_GITCRYPT", "git-crypt")
                self.run([gc, "export-key", keys / f"{name}.key"], cwd=store, extra=env,
                         check=True)
        self._ok(self.brain("normalize", extra=env))
        self._ok(self.brain("version", "--stamp", extra=env))
        self.git(store, "add", "-A")
        hooks = store / ".git" / "hooks"
        commit_hooks = self.root / "build-hooks"
        commit_hooks.mkdir()
        for f in hooks.iterdir() if hooks.is_dir() else ():
            if f.name != "post-commit":
                shutil.copy2(f, commit_hooks / f.name)
        self.git(store, "-c", f"core.hooksPath={commit_hooks}", "commit", "-qm",
                 "brain sync: init", extra={**env, **git_dates(T0)})
        for date, message, files in (VARIANTS[variant]() if variant else ()):
            for relp, text in files.items():
                (store / relp).parent.mkdir(parents=True, exist_ok=True)
                (store / relp).write_text(text, encoding="utf-8")
            self.git(store, "add", "--", *files)
            self.git(store, "-c", f"core.hooksPath={commit_hooks}", "commit", "-qm", message,
                     extra={"BRAIN_DIR": str(store), **tclock(date), **git_dates(date)})
        return store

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


class SandboxCase(unittest.TestCase):
    """A TestCase with a fresh Sandbox per test, a fast-tier one in `test_fast_*`."""

    def setUp(self):
        self.sb = Sandbox(fast=is_fast_tier(self))
        self.addCleanup(self.sb.close)


def quiet(stderr: str) -> str:
    """stderr without the test clock's once-per-run "clock overridden" line."""
    return "".join(ln for ln in stderr.splitlines(keepends=True) if "clock overridden" not in ln)


def calls_by_function(path: Path, predicate) -> list:
    """(innermost enclosing function name, line) of every call in `path` for
    which `predicate(ast.Call)` is true; "<module>" outside any function."""
    import ast  # noqa: PLC0415
    found = []

    class Visitor(ast.NodeVisitor):
        stack = ["<module>"]

        def visit_FunctionDef(self, node):
            self.stack.append(node.name)
            self.generic_visit(node)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Call(self, node):
            if predicate(node):
                found.append((self.stack[-1], node.lineno))
            self.generic_visit(node)

    Visitor().visit(ast.parse(path.read_text(encoding="utf-8")))
    return found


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
