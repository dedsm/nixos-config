"""The rules that keep the suite fast, enforced (docs/brain-skill.md, "Writing
tests"): source scans of every module in tests/ except the fixture itself.

- no `time.sleep`: inject the clock, use sub-second timeouts, wait on events;
- no repository or key is made outside the fixture: no `git init`, no gpg key
  generation, no `git-crypt init` (stores come from `Sandbox.mkstore`'s
  per-process templates, empty repositories from `Sandbox.empty_repo`);
- no program is spawned except through the fixture (`Sandbox.run`, `.popen`,
  `.git`, `.brain`), so every spawn gets the sandbox's isolation and gpg use
  is recorded;
- no commit message literal after `-m` (or `-qm`, `-am`, ...) that is not a
  generated one (G6), except inside an `assert…Refused` helper, which checks
  the refusal;
- no contract checked or golden written by hand: the fixture checks every
  `--json` document a CLI call prints against its schema, and
  `fixture.assert_golden` is the one golden comparison (no `schemacheck.check`
  call and no `BRAIN_UPDATE_GOLDEN` read in a test module).

Each rule has an allow-list of (file, function) with the reason. A new
exception goes there, with its reason, never into the scan. The fast tier's
tool-free rule is test_fast_harness.FastTierHasNoTools."""

from __future__ import annotations

import ast
import unittest

from fixture import HERE, budget, parsed

# Modules the rules do not apply to: the fixture is where the allowed versions
# of all three live; the runner spawns its own workers by design.
EXEMPT = {"fixture.py", "prun.py"}

# (file, innermost function) -> why it may sleep.
SLEEP_ALLOWED = {
    ("fake_dstask.py", "main"): "the fake dstask's `timeout` mode IS a hanging dstask; "
                                "callers pass a sub-second or bounded timeout",
}
# (file, innermost function) -> why it may make a repository or a key.
MAKE_ALLOWED: dict = {}
# (file, innermost function) -> why it may spawn on its own.
SPAWN_ALLOWED: dict = {}
# (file, innermost function) -> why it may call schemacheck or read BRAIN_UPDATE_GOLDEN.
CONTRACT_ALLOWED = {
    ("test_fast_harness.py", "test_the_checker"): "tests the schema checker itself",
}

_SUBPROCESS_SPAWNS = ("run", "Popen", "call", "check_call", "check_output", "getoutput",
                      "getstatusoutput")
_OS_SPAWNS = ("system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp",
              "execv", "execve", "execvp", "execvpe", "execl", "execle", "execlp", "execlpe",
              "spawnv", "spawnve", "spawnvp", "spawnvpe", "spawnl", "spawnle", "spawnlp",
              "spawnlpe")
_KEYGEN = ("--gen-key", "--quick-gen-key", "--full-generate-key", "--generate-key",
           "--full-gen-key", "--quick-generate-key")


def modules():
    return sorted(p for p in HERE.glob("*.py") if p.name not in EXEMPT)


def _strings(node) -> list:
    """Every string constant among a call's arguments (lists and tuples flattened)."""
    out = []
    for arg in [*node.args, *(k.value for k in node.keywords)]:
        for sub in ast.walk(arg):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                out.append(sub.value)
    return out


def _dotted(func) -> str:
    """`a.b.c` for a call's function, the last names only ('' when not a name)."""
    parts = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        parts.append(func.id)
    return ".".join(reversed(parts))


def is_sleep(call: ast.Call) -> bool:
    name = _dotted(call.func)
    return name == "time.sleep" or name == "sleep"


def _gitlike(word: str) -> bool:
    """A name or path that may be git or git-crypt: `git`, `/x/bin/git`,
    `git_in`, `git_bin`, `GIT`, `git-crypt`, `gitcrypt`, or `gc` (the
    fixture's name for a git-crypt binary)."""
    w = word.rsplit("/", 1)[-1].lower()
    return "git" in w or "crypt" in w or w == "gc"


def _argv0(call: ast.Call):
    """The first element of a call's first argument when that is an argv
    list or tuple: a string, or the identifier of a Name or Attribute."""
    if not call.args or not isinstance(call.args[0], (ast.List, ast.Tuple)):
        return None
    elts = call.args[0].elts
    if not elts:
        return None
    first = elts[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    if isinstance(first, ast.Name):
        return first.id
    if isinstance(first, ast.Attribute):
        return first.attr
    return None


def makes_repo_or_key(call: ast.Call) -> bool:
    """`init` run by anything that may be git or git-crypt: the callee's own
    name (`git`, `git_in`), the program an argv list starts with (a string,
    or a variable such as `self.git_bin`, `GIT` or `gc`), or a git-like
    word among the arguments; or any gpg key generation."""
    words = _strings(call)
    if any(w in _KEYGEN for w in words):
        return True
    if "init" not in words:
        return False
    callee = _dotted(call.func).split(".")[-1]
    argv0 = _argv0(call)
    return (_gitlike(callee) or (argv0 is not None and _gitlike(argv0))
            or any(_gitlike(w) for w in words if w != "init"))


def spawns(call: ast.Call) -> bool:
    name = _dotted(call.func)
    owner, _, attr = name.rpartition(".")
    if owner.split(".")[-1:] == ["subprocess"] and attr in _SUBPROCESS_SPAWNS:
        return True
    if owner.split(".")[-1:] == ["os"] and attr in _OS_SPAWNS:
        return True
    return name in ("pty.spawn", "pty.fork")


def hidden_spawn_imports(tree) -> list:
    """`from subprocess import run`, `import subprocess as sp`, `from os import
    system`: names the scan above would not see."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in ("subprocess", "pty", "os"):
            allowed = {"subprocess": ("CompletedProcess", "DEVNULL", "PIPE", "STDOUT",
                                      "TimeoutExpired", "CalledProcessError"),
                       "pty": (), "os": ()}[node.module]
            for a in node.names:
                if node.module == "os" and a.name not in _OS_SPAWNS:
                    continue
                if a.name not in allowed:
                    found.append((node.lineno, f"from {node.module} import {a.name}"))
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in ("subprocess", "os", "pty") and a.asname:
                    found.append((node.lineno, f"import {a.name} as {a.asname}"))
    return found


def _message_flag(word) -> bool:
    """`-m`, or short options ending in it (`-qm`, `-am`): the next word is a
    commit message."""
    return (isinstance(word, str) and word.startswith("-") and not word.startswith("--")
            and word.endswith("m") and len(word) >= 2)


def _literal(node):
    """A string literal's text, an f-string's with `1` for each placeholder (a
    version, a count), or None (a name, a call: not checkable here)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "1" for v in node.values)
    return None


def free_text_messages(tree, ok) -> list:
    """(line, message) of every literal message after a `-m`-like word in a
    call's arguments (nested lists and tuples too) that `ok` rejects, outside
    any call to an `assert…Refused` helper."""
    bad = []

    def seqs(call):
        yield call.args
        for sub in ast.walk(call):
            if isinstance(sub, (ast.List, ast.Tuple)):
                yield sub.elts

    def visit(node, refused):
        if isinstance(node, ast.Call):
            name = _dotted(node.func).rsplit(".", 1)[-1]
            if name.startswith("assert") and name.endswith("Refused"):
                refused = True
            if not refused:
                for elts in seqs(node):
                    for a, b in zip(elts, elts[1:]):
                        if isinstance(a, ast.Constant) and _message_flag(a.value):
                            text = _literal(b)
                            if text is not None and not ok(text):
                                bad.append((b.lineno, text))
        for child in ast.iter_child_nodes(node):
            visit(child, refused)
    visit(tree, False)
    return sorted(set(bad))


def checks_contract_by_hand(call: ast.Call) -> bool:
    """`schemacheck.check(...)`, or any call with the literal BRAIN_UPDATE_GOLDEN
    as an argument (`os.environ.get("BRAIN_UPDATE_GOLDEN")`)."""
    if _dotted(call.func) == "schemacheck.check":
        return True
    return any(isinstance(a, ast.Constant) and a.value == "BRAIN_UPDATE_GOLDEN"
               for a in call.args)


def violations(predicate, allowed: dict) -> list:
    from fixture import calls_by_function  # noqa: PLC0415
    bad = []
    for path in modules():
        for func, line in calls_by_function(path, predicate):
            if (path.name, func) not in allowed:
                bad.append(f"{path.name}:{line} in {func}")
    return bad


@budget(1.0, "scans every test module; the first rule a worker runs parses them all (cached after)")
class Rules(unittest.TestCase):
    def test_no_sleep_outside_the_allow_list(self):
        self.assertEqual(violations(is_sleep, SLEEP_ALLOWED), [],
                         "no real sleeps in tests: inject the clock (BRAIN_NOW/BRAIN_TODAY), "
                         "use a sub-second timeout, or wait on the event")

    def test_no_repository_or_key_made_outside_the_fixture(self):
        self.assertEqual(violations(makes_repo_or_key, MAKE_ALLOWED), [],
                         "stores come from Sandbox.mkstore (built once per process), empty "
                         "repositories from Sandbox.empty_repo; keys only at template time")

    def test_no_spawn_outside_the_fixture(self):
        self.assertEqual(violations(spawns, SPAWN_ALLOWED), [],
                         "spawn through the fixture: Sandbox.run / .popen / .git / .brain")
        hidden = [f"{p.name}:{ln}: {what}" for p in modules()
                  for ln, what in hidden_spawn_imports(parsed(p))]
        self.assertEqual(hidden, [])

    def test_no_free_text_commit_message(self):
        """G6: every commit is made with a generated message. A test that means
        to show a free-text message refused passes it inside assertG6Refused."""
        from fixture import load_brain  # noqa: PLC0415
        ok = load_brain()._g6_ok
        bad = [f"{p.name}:{ln}: {text!r}" for p in [*modules(), HERE / "fixture.py"]
               for ln, text in free_text_messages(parsed(p), ok)]
        self.assertEqual(bad, [], "commit messages are generated (G6): drop -m and let the "
                                  "CLI write it, use a generated form, or wrap the call in "
                                  "assertG6Refused")

    def test_no_contract_checked_or_golden_written_by_hand(self):
        self.assertEqual(violations(checks_contract_by_hand, CONTRACT_ALLOWED), [],
                         "the fixture checks every --json output against its schema "
                         "(fixture.contract_errors for a document no CLI call printed); "
                         "compare a golden with fixture.assert_golden")

    def test_every_allow_list_entry_still_names_a_real_call(self):
        """A stale exception would quietly allow the next one."""
        from fixture import calls_by_function  # noqa: PLC0415
        for allowed, predicate in ((SLEEP_ALLOWED, is_sleep), (MAKE_ALLOWED, makes_repo_or_key),
                                   (SPAWN_ALLOWED, spawns),
                                   (CONTRACT_ALLOWED, checks_contract_by_hand)):
            for (name, func), why in allowed.items():
                with self.subTest(entry=(name, func)):
                    self.assertTrue(why.strip())
                    hits = calls_by_function(HERE / name, predicate)
                    self.assertIn(func, [f for f, _ in hits])


class TheScansSeeWhatTheyClaim(unittest.TestCase):
    """Each predicate on snippets: what it must catch and what it must not."""

    def calls(self, src):
        return [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call)]

    def check(self, predicate, hits, misses):
        for src in hits:
            with self.subTest(hit=src):
                self.assertTrue(any(predicate(c) for c in self.calls(src)), src)
        for src in misses:
            with self.subTest(miss=src):
                self.assertFalse(any(predicate(c) for c in self.calls(src)), src)

    def test_sleep(self):
        self.check(is_sleep, ["time.sleep(1)", "sleep(0.1)"],
                   ["time.monotonic()", "b._run([PY, '-c', 'import time; time.sleep(3)'], 0.5)"])

    def test_repo_or_key(self):
        self.check(makes_repo_or_key,
                   ['self.sb.git(store, "init", "-q")', 'run(["git", "init", "-q", path])',
                    'run(["/nix/store/x-git/bin/git", "init"])', 'run(["git-crypt", "init"])',
                    'run([gpg, "--batch", "--quick-gen-key", "t@x"])',
                    'self.git_in(store, "init", "-q", "-b", "main")',
                    'self.sb.run([self.git_bin, "init", "-q", path])',
                    'self.sb.run([GIT, "init"])', 'self.sb.run([gc, "init"])',
                    'self.sb.run(("git", "-C", path, "init"))'],
                   ['self.sb.brain("init", dest)', 'self.sb.git(store, "add", "init.md")',
                    'self.sb.empty_repo(path, bare=True)',
                    'self.sb.run([sys.executable, BRAIN_PY, "init", dest])',
                    'self.sb.run([GIT, "status"])'])

    def test_free_text_messages(self):
        ok = {"store: 1 file", "log"}.__contains__
        hits = ['self.ok("commit", "-m", "my words", p)', 'git("commit", "-qm", "x")',
                'run(["git", "commit", "-q", "-m", "drop"])', 'self.ok("commit", "-m", f"add {s}")',
                'self.git(s, "-c", "a=b", "commit", "-am", "fix")']
        misses = ['self.ok("commit", "-m", "store: 1 file", p)', 'git("commit", "-qm", "log")',
                  'self.assertG6Refused(self.b("commit", "-m", "my words"))',
                  'self.git("commit", "-m", msg)', 'self.ok("commit", "--message-file", "x")',
                  'self.ok("new", "--multi", "y")']
        for src in hits:
            with self.subTest(hit=src):
                self.assertTrue(free_text_messages(ast.parse(src), ok), src)
        for src in misses:
            with self.subTest(miss=src):
                self.assertFalse(free_text_messages(ast.parse(src), ok), src)

    def test_spawn(self):
        self.check(spawns, ["subprocess.run(c)", "subprocess.Popen(c)", "os.system(c)",
                            "os.execv(p, a)", "pty.spawn(c)"],
                   ["self.sb.run(c)", "mock.patch.object(b.subprocess, 'run')",
                    "subprocess.CompletedProcess(a, 0)", "os.path.join(a)"])
        tree = ast.parse("from subprocess import run\nimport subprocess as sp\n"
                         "from subprocess import DEVNULL\nfrom os import system\n")
        self.assertEqual([w for _, w in hidden_spawn_imports(tree)],
                         ["from subprocess import run", "import subprocess as sp",
                          "from os import system"])

    def test_contract_by_hand(self):
        self.check(checks_contract_by_hand,
                   ["schemacheck.check(doc, schema)",
                    'os.environ.get("BRAIN_UPDATE_GOLDEN")'],
                   ["fixture.assert_golden(self, 'day.json', doc)", "contract_errors(doc)",
                    'os.environ.get("BRAIN_TEST")'])


if __name__ == "__main__":
    unittest.main()
