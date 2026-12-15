"""Fast tier: `brain.write/1` (design v21 §1.13, lean), the result of every
write that commits: the document builder, its schema and goldens, and the refusal
codes (every code the CLI can emit is in the schema's enum and the design's
list); what a failed commit means; a locked, plain or absent store's answer."""

from __future__ import annotations

import ast
import json
import os
import unittest

import fixture
from fixture import BRAIN_PY, SandboxCase, budget, load_brain, tree_bytes
from workload import WorkloadCase


class WriteDoc(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def success(self):
        return self.b._write_doc(
            "set", ["set", "project-x", "status", "planned"], ok=True,
            paths=["projects/project-x.md"], regenerated=["index.md"],
            commit={"id": "<commit>", "message": "projects: 1 file"},
            push={"state": "skipped", "detail": None})

    def refusal(self):
        return self.b._write_doc(
            "set", ["set", "project-x", "next", "x"], ok=False,
            refusal=self.b.Refused("dirty", "projects/project-x.md has uncommitted changes "
                                   "(another session, or an edit in progress): commit or "
                                   "discard them first", "brain commit projects/project-x.md"))

    def test_the_builders_documents_are_the_contracts(self):
        """The slow tier's real documents (test_slow_do) are normalised to the
        same goldens (`<commit>` for the id): the builder's must equal them."""
        with self.subTest("the registry names the contract"):
            self.assertEqual(self.b.CONTRACTS["brain.write"], 1)
            self.assertEqual(self.success()["schema"], "brain.write/1")
        for name, doc in (("write.json", self.success()), ("write-refusal.json", self.refusal())):
            with self.subTest(f"{name}: the schema and the golden"):
                self.assertEqual(fixture.contract_errors(doc), [])
                fixture.assert_golden(self, name, doc)
        with self.subTest("every key is always present"):
            self.assertEqual(set(self.success()), set(self.refusal()))
            self.assertEqual(set(self.success()), set(fixture.schema("brain.write")["required"]))
            bare = self.b._write_doc("set", ["set"], ok=True)
            self.assertEqual((bare["paths"], bare["regenerated"], bare["commit"], bare["push"],
                              bare["refusal"], bare["notes"]), ([], [], None, None, None, []))

    @budget(1.0, "parses brain.py (once per process, shared through fixture.parsed)")
    def test_the_refusal_codes_are_the_schemas_and_every_one_the_cli_emits_is_known(self):
        enum = fixture.schema("brain.write")["properties"]["refusal"]["properties"]["code"]["enum"]
        self.assertEqual(list(self.b.REFUSAL_CODES), enum)
        used = set()
        for node in ast.walk(fixture.parsed(BRAIN_PY)):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None)
                if name == "Refused" and node.args and isinstance(node.args[0], ast.Constant):
                    used.add(node.args[0].value)
                for kw in node.keywords:
                    if kw.arg in ("refusal", "code") and isinstance(kw.value, ast.Constant) \
                            and isinstance(kw.value.value, str) and name in ("die", "Refused"):
                        used.add(kw.value.value)
        self.assertTrue(used >= {"dirty", "gate", "sign", "invalid", "not_found"}, used)
        self.assertEqual(sorted(used - set(self.b.REFUSAL_CODES)), [])


class CommitFailures(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def test_a_failed_commit_is_reported_by_its_one_line(self):
        trace = ("Traceback (most recent call last):\n  File \"brain.py\", line 1, in <module>\n"
                 "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff\n")
        # (behaviour, stderr, code, the message (whole, or a part), what it must not say)
        for what, err, code, says, never in (
                ("a crashed hook: the error line, not the traceback header", trace, "commit",
                 "UnicodeDecodeError", "Traceback"),
                ("a hook's own message: its first line", "simulated: no\nmore detail\n",
                 "commit", "git commit failed: simulated: no", "more detail")):
            with self.subTest(what):
                ref = self.b._commit_refusal(self.b.RunResult("unavailable", "", "exit 1", 1, err))
                self.assertEqual(ref.code, code)
                self.assertIn(says, ref.message)
                self.assertNotIn(never, ref.message)

    def test_a_rollback_that_cannot_unstage_does_not_claim_the_store_is_as_it_was(self):
        b = self.b
        b._git_store = lambda *a, **k: b.RunResult("unavailable", "", "boom", 128, "fatal: boom")
        b.brain_dir = lambda: self.sb.root
        with self.assertRaises(RuntimeError) as caught:
            b._rollback({}, {}, [], ["projects/x.md"])
        self.assertIn("could not unstage", str(caught.exception))
        self.assertIn("reset -q", str(caught.exception))


def _locked(b):
    b._crypt_state = lambda hooks=True: b.CryptState(
        "locked", "no key on this checkout", "brain encrypt --unlock (needs your GPG key)",
        needs_key=True)


def _plain(b):
    b._crypt_state = lambda hooks=True: b.CryptState(
        "plain", "never encrypted", "brain init a new store and move the content")


class States(WorkloadCase):
    """A locked, plain or absent store answers a write with a document (exit 1)
    and touches nothing, whatever the verb; `edit`, which has no document,
    refuses on stderr. None of them prompts for an unlock under the test."""

    def run_refused(self, argv, setup, extra=None):
        """(stdout, stderr) of a refused write (exit 1), the store unchanged."""
        before = tree_bytes(self.store)
        code, out, err = self.inproc(*argv, setup=setup, extra=extra)
        self.assertEqual(code, 1, err)
        self.assertEqual(tree_bytes(self.store), before, f"{argv}: a refusal changed the store")
        return out, err

    def test_every_write_refuses_with_its_state(self):
        none = self.sb.root / "none"
        # (state, argv, setup, extra, code, what the message or remedy says)
        rows = [("locked", argv, _locked, None, "locked", "brain encrypt --unlock")
                for argv in (["do", "--json", "set", "x", "next", "y"],
                             ["capture", "x", "--commit", "--json"],
                             ["capture", "--drop", "e-00000000", "--json"])]
        rows += [("plain", argv, _plain, None, "plain", "not encrypted")
                 for argv in (["do", "--json", "set", "x", "next", "y"],
                              ["capture", "x", "--commit", "--json"])]
        rows += [("absent", ["do", "--json", "set", "x", "next", "y"], None,
                  {"BRAIN_DIR": str(none)}, "invalid", f"no brain store at {none.resolve()}")]
        for state, argv, setup, extra, code, says in rows:
            with self.subTest(f"{state}: {argv}"):
                out, _ = self.run_refused(argv, setup, extra)
                doc = json.loads(out)
                ref = doc["refusal"]
                self.assertEqual(ref["code"], code)
                self.assertIn(says, f"{ref['message']} {ref['remedy']}")
                self.assertNotIn("~/brain", out, "the default store is never named")

    def test_edit_refuses_a_locked_or_a_plain_store(self):
        self.seed("minimal")
        for state, setup, says in (("locked", _locked, "store is locked"),
                                   ("plain", _plain, "not encrypted")):
            with self.subTest(state):
                out, err = self.run_refused(["edit", "project-x"], setup,
                                            {"EDITOR": "false", "VISUAL": ""})
                self.assertEqual(out, "")
                self.assertIn(says, err)
                self.assertNotIn("unlocking it first", err)


class DeferredPush(SandboxCase):
    """`BRAIN_HOOK_PUSH=defer` (set by every writer that reports its push) keeps
    the post-commit hook from pushing; the hook still warms the activity cache."""

    def test_the_hook_pushes_unless_the_push_is_deferred(self):
        from unittest import mock  # noqa: PLC0415
        for env, pushed in (({"BRAIN_HOOK_PUSH": "defer"}, []), ({}, [1])):
            with self.subTest(env):
                pushes, runs = [], []
                with mock.patch.dict(os.environ, {**self.sb.env, **env}, clear=True):
                    b = load_brain()
                    b._post_commit_push = lambda say: pushes.append(1)
                    b._run = lambda cmd, **kw: runs.append(cmd)
                    self.assertEqual(b._hook_post_commit([]), 0)
                self.assertEqual(pushes, pushed)
                if not pushed:
                    self.assertEqual(len(runs), 1)          # the detached `activity --warm`


if __name__ == "__main__":
    unittest.main()
