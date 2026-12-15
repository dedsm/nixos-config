"""The hook shims and the hooks check (fast tier: text and files only; the
installer, git's own view of the hooks directory and the hooks running under
git are in test_slow_hooks.py)."""

from __future__ import annotations

import shlex
import sys
import unittest
from unittest import mock

from fixture import BRAIN_PY, SandboxCase, load_brain


class Shim(SandboxCase):
    def test_the_shim_of_each_hook(self):
        b = load_brain()
        self.assertEqual(list(b.HOOKS), ["pre-commit", "commit-msg", "pre-push", "post-commit"])
        with self.subTest("unsubstituted: this interpreter and this script"):
            shim = b._hook_shim("pre-commit")
            lines = shim.splitlines()
            self.assertEqual(lines[:2], ["#!/bin/sh", "# brain-hook pre-commit v1"])
            self.assertEqual(len(lines), 3)
            self.assertTrue(lines[2].startswith("exec "), lines[2])
            self.assertTrue(lines[2].endswith(' hook pre-commit "$@"'), lines[2])
            words = shlex.split(lines[2][len("exec "):-len(' "$@"')])
            self.assertEqual(words, [sys.executable, str(BRAIN_PY), "hook", "pre-commit"])
            self.assertEqual(b._shim_target(shim), [sys.executable, str(BRAIN_PY)])
        with self.subTest("the build's substituted command"):
            with mock.patch.object(b, "_SELF", "/nix/store/x-brain/bin/brain"):
                line = b._hook_shim("post-commit").splitlines()[2]
            self.assertEqual(line, 'exec /nix/store/x-brain/bin/brain hook post-commit "$@"')
        with self.subTest("a path with spaces is quoted"):
            with mock.patch.object(b, "_SELF", "/tmp/a b/brain"):
                line = b._hook_shim("pre-commit").splitlines()[2]
            self.assertIn("'/tmp/a b/brain'", line)
        with self.subTest("a script that is no shim has no target"):
            self.assertIsNone(b._shim_target("#!/bin/sh\necho hi\n"))

    def test_an_unknown_hook_is_refused(self):
        with self.assertRaises(KeyError):
            load_brain()._hook_shim("post-merge")
        r = self.sb.brain("hook", "post-merge")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("unknown hook 'post-merge' (hooks: pre-commit, commit-msg, pre-push, "
                      "post-commit)", r.stderr)


class Check(SandboxCase):
    """`brain hooks --check` on shims written by hand (no git: the fast tier's
    git stub answers nothing, which is itself a problem the check names)."""

    def test_every_problem_is_named_and_nothing_is_repaired(self):
        b = load_brain()
        store = self.sb.root / "s"
        hooks = store / ".git" / "hooks"
        hooks.mkdir(parents=True)
        for name in b.HOOKS:
            (hooks / name).write_text(b._hook_shim(name), encoding="utf-8")
            (hooks / name).chmod(0o755)
        (hooks / "pre-commit").write_text("#!/bin/sh\n# brain-hook pre-commit v1\necho hi\n",
                                          encoding="utf-8")
        (hooks / "commit-msg").write_text("#!/bin/sh\nexec true\n", encoding="utf-8")
        (hooks / "pre-push").write_text('#!/bin/sh\n# brain-hook pre-push v1\n'
                                        'exec /nonexistent/brain hook pre-push "$@"\n',
                                        encoding="utf-8")
        (hooks / "pre-push").chmod(0o644)
        (hooks / "post-commit").unlink()
        before = {p.name: (p.read_bytes(), p.stat().st_mode) for p in hooks.iterdir()}
        r = self.sb.brain("hooks", "--check", extra={"BRAIN_DIR": str(store)})
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(r.stderr.splitlines(), [
            "brain hooks: commit gate not installed — `brain hooks --install`:",
            "  pre-commit: no `exec … hook pre-commit` line",
            "  commit-msg: no `# brain-hook commit-msg v1` marker",
            "  pre-push: not executable",
            "  pre-push: /nonexistent/brain does not exist",
            "  post-commit: missing",
            "  git cannot say where it runs hooks from: git: not available in the fast test tier"])
        self.assertEqual({p.name: (p.read_bytes(), p.stat().st_mode) for p in hooks.iterdir()},
                         before, "--check never repairs")


class Source(unittest.TestCase):
    def test_the_post_commit_hook_never_force_pushes(self):
        """The hook and the push it runs (`_post_commit_push`, which a writer
        that deferred the push runs too) name no force option or forced refspec."""
        text = BRAIN_PY.read_text(encoding="utf-8")
        for fn in ("_hook_post_commit", "_post_commit_push"):
            with self.subTest(fn):
                body = text.split(f"\ndef {fn}(")[1].split("\ndef ")[0]
                code = "\n".join(ln for ln in body.splitlines()
                                 if not ln.lstrip().startswith("#"))
                self.assertNotIn("--force", code)
                self.assertNotRegex(code, r"[\"'](-f|\+[^\"']*)[\"']")
        self.assertIn('_git_store("push"', text.split("\ndef _post_commit_push(")[1]
                      .split("\ndef ")[0])


class Init(SandboxCase):
    def test_init_refuses_a_non_empty_directory(self):
        dest = self.sb.root / "fresh"
        dest.mkdir()
        (dest / "x").write_text("x", encoding="utf-8")
        r = self.sb.brain("init", str(dest))
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn(f"{dest} exists and is not empty — init only creates a new store", r.stderr)
        self.assertEqual([p.name for p in dest.iterdir()], ["x"])


if __name__ == "__main__":
    unittest.main()
