"""The hook shims (fast tier: text only; the installer and the checks that
need git are in test_slow_hooks.py)."""

from __future__ import annotations

import shlex
import sys
import unittest
from unittest import mock

from fixture import BRAIN_PY, SandboxCase, load_brain


class Shim(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def test_hook_list(self):
        self.assertEqual(list(self.b.HOOKS), ["pre-commit", "post-commit"])

    def test_shim_shape_unsubstituted(self):
        lines = self.b._hook_shim("pre-commit").splitlines()
        self.assertEqual(lines[0], "#!/bin/sh")
        self.assertEqual(lines[1], "# brain-hook pre-commit v1")
        self.assertTrue(lines[2].startswith("exec "), lines[2])
        self.assertTrue(lines[2].endswith(' hook pre-commit "$@"'), lines[2])
        self.assertEqual(len(lines), 3)
        # without the build's substitution: this interpreter and this script
        words = shlex.split(lines[2][len("exec "):-len(' "$@"')])
        self.assertEqual(words, [sys.executable, str(BRAIN_PY), "hook", "pre-commit"])

    def test_shim_with_substituted_self(self):
        with mock.patch.object(self.b, "_SELF", "/nix/store/x-brain/bin/brain"):
            lines = self.b._hook_shim("post-commit").splitlines()
        self.assertEqual(lines[2], 'exec /nix/store/x-brain/bin/brain hook post-commit "$@"')

    def test_shim_quotes_a_path_with_spaces(self):
        with mock.patch.object(self.b, "_SELF", "/tmp/a b/brain"):
            line = self.b._hook_shim("pre-commit").splitlines()[2]
        self.assertIn("'/tmp/a b/brain'", line)

    def test_shim_target_words(self):
        shim = self.b._hook_shim("pre-commit")
        self.assertEqual(self.b._shim_target(shim), [sys.executable, str(BRAIN_PY)])
        self.assertEqual(self.b._shim_target("#!/bin/sh\necho hi\n"), None)

    def test_unknown_hook_name(self):
        with self.assertRaises(KeyError):
            self.b._hook_shim("commit-msg")


if __name__ == "__main__":
    unittest.main()
