"""`_run`, the one subprocess wrapper: ok / unavailable / timeout, never a
timeout mistaken for empty output. The dstask reader built on it is tested at
its boundary in test_fast_dstask.Reader."""

from __future__ import annotations

import ast
import os
import sys
import time
import unittest
from unittest import mock

from fixture import BRAIN_PY, SandboxCase, budget, calls_by_function, load_brain, parsed

PY = sys.executable


class Run(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_each_outcome(self):
        # (name, argv, input, state, stdout, detail substring, returncode, stderr substring)
        cases = [
            ("ok", [PY, "-c", "print('hi')"], None, "ok", "hi\n", "", 0, ""),
            ("input", [PY, "-c", "import sys; print(sys.stdin.read().upper())"], "abc",
             "ok", "ABC\n", "", 0, ""),
            ("a non-zero exit is unavailable, with its detail and its output",
             [PY, "-c", "import sys; print('out'); sys.exit('boom')"], None,
             "unavailable", "out\n", "boom", 1, "boom"),
            ("a missing binary is unavailable", ["/nonexistent/brain-test-binary"], None,
             "unavailable", "", "not found", None, ""),
        ]
        for name, argv, stdin, state, out, detail, code, err in cases:
            with self.subTest(name):
                r = self.b._run(argv, 10, input_text=stdin)
                self.assertEqual((r.state, r.stdout, r.returncode), (state, out, code))
                self.assertIn(detail, r.detail)
                if detail == "":
                    self.assertEqual(r.detail, "")
                self.assertIn(err, r.stderr)

    @budget(0.5, "a real process killed at a 0.05 s timeout")
    def test_timeout_is_reported(self):
        t0 = time.monotonic()
        r = self.b._run([PY, "-c", "import time; time.sleep(30)"], 0.05)
        self.assertLess(time.monotonic() - t0, 10)          # loose: parallel load
        self.assertEqual((r.state, r.stdout, r.returncode), ("timeout", "", None))
        self.assertIn("timed out", r.detail)

    def test_git_store_check_raises(self):
        import subprocess  # noqa: PLC0415
        with mock.patch.object(self.b, "_run",
                               return_value=self.b.RunResult("unavailable", "", "x", 128, "x")):
            with self.assertRaises(subprocess.CalledProcessError):
                self.b._git_store("status", check=True)


_SUBPROCESS = ("run", "Popen", "call", "check_call", "check_output", "getoutput",
               "getstatusoutput")
_OS = ("system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp")


def spawns(call: ast.Call) -> bool:
    f = call.func
    if not isinstance(f, ast.Attribute):
        return False
    owner = getattr(f.value, "id", None)
    if owner == "subprocess":
        return f.attr in _SUBPROCESS
    if owner == "os":
        return f.attr in _OS or f.attr.startswith(("exec", "spawn"))
    if owner == "pty":
        return f.attr in ("spawn", "fork")
    return False


class OneWrapper(unittest.TestCase):
    @budget(0.5, "parses brain.py (~15k lines) once and walks the tree twice")
    def test_every_spawn_is_inside_run(self):
        with self.subTest("no spawn call outside _run"):
            sites = calls_by_function(BRAIN_PY, spawns)
            self.assertEqual([s for s in sites if s[0] != "_run"], [],
                             "process spawned outside _run")
            self.assertTrue(sites)
        with self.subTest("no spawner imported bare"):
            # `from subprocess import run` or `import os as o` would hide a
            # spawn from the predicate above.
            bad = []
            for node in ast.walk(parsed(BRAIN_PY)):
                if isinstance(node, ast.ImportFrom) and node.module in ("subprocess", "pty"):
                    bad.append((node.lineno, ast.unparse(node)))
                elif isinstance(node, ast.ImportFrom) and node.module == "os":
                    bad += [(node.lineno, ast.unparse(node)) for a in node.names
                            if a.name in _OS or a.name.startswith(("exec", "spawn"))
                            or a.name == "*"]
                elif isinstance(node, ast.Import):
                    bad += [(node.lineno, ast.unparse(node)) for a in node.names
                            if a.name in ("subprocess", "os", "pty") and a.asname]
            self.assertEqual(bad, [])

    def test_predicate_catches_every_spawner(self):
        hits = ["subprocess.run(c)", "subprocess.Popen(c)", "subprocess.getoutput(c)",
                "subprocess.getstatusoutput(c)", "os.system(c)", "os.popen(c)",
                "os.execvp(c, a)", "os.execl(c)", "os.spawnlp(m, c)", "os.posix_spawn(c, a, e)",
                "os.fork()", "pty.spawn(c)"]
        misses = ["os.path.join(a)", "os.environ.get(a)", "subprocess.CalledProcessError(1, c)"]
        for src in hits:
            self.assertTrue(spawns(ast.parse(src).body[0].value), src)
        for src in misses:
            self.assertFalse(spawns(ast.parse(src).body[0].value), src)


class ToolPaths(SandboxCase):
    """git and dstask resolve as: environment override, baked path, PATH."""

    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def test_resolution_order(self):
        with self.subTest("each placeholder appears once in the source"):
            text = BRAIN_PY.read_text(encoding="utf-8")
            self.assertEqual((text.count("@git@"), text.count("@dstask@")), (1, 1))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BRAIN_GIT", None)
            os.environ.pop("BRAIN_DSTASK", None)
            with self.subTest("an unsubstituted placeholder counts as absent"):
                self.assertEqual((self.b._tool("git"), self.b._tool("dstask")), ("git", "dstask"))
            with mock.patch.object(self.b, "_GIT", "/store/x/bin/git"), \
                    mock.patch.object(self.b, "_DSTASK", "/store/y/bin/dstask"):
                with self.subTest("the baked path"):
                    self.assertEqual((self.b._tool("git"), self.b._tool("dstask")),
                                     ("/store/x/bin/git", "/store/y/bin/dstask"))
                with self.subTest("the environment beats the baked path"), \
                        mock.patch.dict(os.environ, {"BRAIN_GIT": "/o/git", "BRAIN_DSTASK": "/o/d"}):
                    self.assertEqual((self.b._tool("git"), self.b._tool("dstask")),
                                     ("/o/git", "/o/d"))

    def test_run_resolves_a_bare_git(self):
        fake = self.sb.root / "fakegit"
        fake.write_text("#!/bin/sh\necho \"$0:$*\"\n", encoding="utf-8")
        fake.chmod(0o755)
        with mock.patch.dict(os.environ, {"BRAIN_GIT": str(fake)}):
            r = self.b._run(["git", "status", "-s"], 10)
            self.assertEqual((r.state, r.stdout.strip()), ("ok", f"{fake}:status -s"))
            # a commit verb is still recognised through the override
            os.environ.update({"BRAIN_TEST": "1", "BRAIN_TODAY": "2026-12-09"})
            os.environ.pop("BRAIN_TEST_ALLOW_COMMIT", None)
            with self.assertRaises(SystemExit):
                self.b._run(["git", "commit", "-m", "store: 1 file"], 10)


if __name__ == "__main__":
    unittest.main()
