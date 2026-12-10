"""Test fixtures: the acceptance preamble's isolation, `mkhooks` and `mkstore`, in Python.

Every test that runs the CLI goes through a `Sandbox`: a scratch root with an
empty global git config (no signing, no hooksPath), `GIT_CONFIG_NOSYSTEM`, a
throwaway `GNUPGHOME`, its own `HOME` and XDG directories, and none of the
caller's clock or store variables. Nothing here can reach `~/brain`, the real
keyring or the real gpg-agent.

A fast-tier sandbox (any test module named `test_fast_*`) also shadows git,
dstask, git-crypt and gnupg on PATH with stubs that fail, so a fast test sees
the same tool set on a dev machine as in the CLI's Nix build, which has none
of them.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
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


def load_brain():
    """A fresh import of brain.py as a module, so its caches (the clock, the
    random source) start empty. Patch os.environ around it, not after."""
    spec = importlib.util.spec_from_file_location("brain_under_test", BRAIN_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git_dates(date: str, time: str = "09:00:00", tz: str = "+01:00") -> dict:
    """Fixed author and committer dates for one commit."""
    stamp = f"{date}T{time}{tz}"
    return {"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}


def tclock(date: str) -> dict:
    """The preamble's `tclock`: a fixed test clock, commits allowed (fixtures only)."""
    return {"BRAIN_TEST": "1", "BRAIN_TEST_ALLOW_COMMIT": "1", "BRAIN_TODAY": date}


class Sandbox:
    """One isolated scratch environment. `env` is the base environment every
    subprocess gets; pass `extra` to add to it and `unset` to drop names.
    `fast` puts failing stubs for FAST_TIER_BLOCKED first on PATH."""

    def __init__(self, fast: bool = False):
        self.fast = fast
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
              cwd: str | Path | None = None, timeout: float = 60) -> subprocess.CompletedProcess:
        return subprocess.run([PYTHON, str(BRAIN_PY), *map(str, args)], input=input_text,
                              capture_output=True, text=True, timeout=timeout,
                              env=self.environ(extra, unset), cwd=cwd or self.root)

    def git(self, store: Path, *args, extra: dict | None = None,
            check: bool = True) -> subprocess.CompletedProcess:
        r = subprocess.run(["git", "-C", str(store), *map(str, args)], capture_output=True,
                           text=True, env=self.environ(extra), timeout=60)
        if check and r.returncode != 0:
            raise AssertionError(f"git {' '.join(map(str, args))} failed:\n{r.stderr}")
        return r

    # -- the preamble's helpers --------------------------------------------

    def has_hooks(self) -> bool:      # true once `brain hooks` exists (WP2)
        return self.brain("hooks", "-h").returncode == 0

    def has_crypt(self) -> bool:      # true once `brain encrypt` exists (WP8)
        return self.brain("encrypt", "-h").returncode == 0

    def mkhooks(self, store: Path) -> None:
        """The hooks exactly as the activation installs them. Before WP2 there
        is no installer and no test needs a hook."""
        if self.has_hooks():
            r = self.brain("hooks", "--install", extra={"BRAIN_DIR": str(store)})
            if r.returncode != 0:
                raise AssertionError(f"brain hooks --install failed:\n{r.stderr}")

    def mkstore(self, name: str, plain: bool = False) -> Path:
        """A stamped store with one commit at T0 and the hooks. Encrypted once
        `brain encrypt` exists, unless `plain`; before that `plain` is ignored."""
        store = self.root / name
        if store.exists():
            shutil.rmtree(store)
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
                self._ok(self.brain("encrypt", "--init", "--no-gpg", extra=env))
                gc = self.env.get("BRAIN_GITCRYPT", "git-crypt")
                subprocess.run([gc, "export-key", str(keys / f"{name}.key")], cwd=store,
                               env=self.environ(env), check=True, capture_output=True)
        self._ok(self.brain("normalize", extra=env))
        self._ok(self.brain("version", "--stamp", extra=env))
        self.git(store, "add", "-A")
        self.git(store, "commit", "-qm", "brain sync: init", extra={**env, **git_dates(T0)})
        return store

    @staticmethod
    def _ok(r: subprocess.CompletedProcess) -> None:
        if r.returncode != 0:
            raise AssertionError(f"{r.args} failed ({r.returncode}):\n{r.stdout}{r.stderr}")

    # -- teardown ------------------------------------------------------------

    def close(self) -> None:
        gpgconf = None if self.fast else shutil.which("gpgconf", path=self.env.get("PATH"))
        if gpgconf:
            subprocess.run([gpgconf, "--kill", "all"], env=self.environ(),
                           capture_output=True, timeout=30)
        shutil.rmtree(self.root, ignore_errors=True)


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
