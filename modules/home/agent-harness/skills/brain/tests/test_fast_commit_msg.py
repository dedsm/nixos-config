"""`brain commit`'s pure parts (fast tier: no git): the generated messages and
the GENERATED_MESSAGES exemption, the version-skew guard's choice of stamp, and
the path refusals that come before anything is staged. The same rules end to
end, on a real store, are test_slow_commit's; the writers' own messages that
git records are round-tripped in test_slow_sync."""

from __future__ import annotations

import contextlib
import io
import os
import unittest
from unittest import mock

from fixture import SandboxCase, load_brain

TRAILER = "\n\nBrain-Mechanical: true"


class CommitMessage(SandboxCase):
    def test_the_message_for_each_set_of_staged_paths(self):
        b = load_brain()
        cases = [
            ("one file", ["projects/p1.md"], False, "projects: 1 file"),
            ("two files, plural", ["projects/p1.md", "projects/p2.md"], False, "projects: 2 files"),
            ("buckets in the fixed order, joined by semicolons",
             ["projects/p1.md", "goals/g1.md", "resources/r1.md", "resources/r2.md"], False,
             "goals: 1 file; projects: 1 file; resources: 2 files"),
            ("the log suffix", ["resources/a.md", "resources/b.md"], True,
             "resources: 2 files, log"),
            ("a log entry alone", [], True, "log"),
            ("log.md as a staged path is the log entry, not a root-level file", ["log.md"],
             False, "log"),
            ("log.md beside a page", ["log.md", "projects/p1.md"], False, "projects: 1 file, log"),
            ("modules are their own bucket", ["modules/a.toml", "modules/b.toml"], False,
             "modules: 2 files"),
            ("modules come after the pages", ["modules/a.toml", "resources/x.md", "log.md"],
             False, "resources: 1 file; modules: 1 file, log"),
            ("root-level files count as store", ["modules/a.toml", "AGENTS.md"], False,
             "modules: 1 file; store: 1 file"),
            ("the stamp counts as store", [".brain-version"], False, "store: 1 file"),
            ("a foreign directory counts as store", ["AGENTS.md", ".agents/rules/x.md"], False,
             "store: 2 files"),
            ("no page name in any message", ["projects/pat-doe-review.md", "areas/sam-roe.md"],
             True, "projects: 1 file; areas: 1 file, log"),
        ]
        for name, paths, log, want in cases:
            with self.subTest(name):
                got = b._commit_message(paths, log)
                self.assertEqual(got, want)
                self.assertTrue(b.is_generated_message(got), got)
        with self.subTest("nothing staged is an error"), self.assertRaises(ValueError):
            b._commit_message([], False)


class GeneratedMessages(SandboxCase):
    def test_every_form_a_writer_produces_matches(self):
        b = load_brain()
        for bucket in b.MESSAGE_BUCKETS:
            for text in (b._commit_message([f"{bucket}/x.md"], False),
                         b._commit_message([f"{bucket}/x.md", f"{bucket}/y.md"], True)):
                with self.subTest(text=text):
                    self.assertTrue(b.is_generated_message(text))
        for text in ("goals: 1 file; projects: 3 files; mocs: 12 files, log", "modules: 4 files",
                     "projects: 1 file; modules: 1 file, log"):
            with self.subTest(text=text):
                self.assertTrue(b.is_generated_message(text))
        # the fixed forms, as documented, with and without the trailer
        for text, documented in ((b.msg_stamp(20), "brain sync: stamp v20"),
                                 (b.msg_refresh(19, 20),
                                  "brain sync: mechanical refresh (v19 → v20)"),
                                 (b.msg_refresh(None, 20),
                                  "brain sync: mechanical refresh (v? → v20)"),
                                 (b.msg_rotate_log(150), "brain rotate-log: 150 entries")):
            with self.subTest(form=documented):
                self.assertEqual(text, documented)
                for variant in (text, text + TRAILER, text + TRAILER + "\n"):
                    self.assertTrue(b.is_generated_message(variant), variant)

    def test_free_text_and_the_removed_forms_never_match(self):
        """Free text, a near miss, and the two forms removed before they were
        ever released (no automatic merge, no transfer verb)."""
        b = load_brain()
        for text in ("meeting with pat-doe", "projects: 1 file about pat-doe",
                     "pat-doe: 1 file", "projects: x files", "projects: 1 file, logs",
                     "brain sync: stamp v20 for pat-doe", "projects: 1 file\n\nsome notes",
                     "projects: 1 file" + TRAILER + "\nextra", "brain sync: stamp v",
                     "", "log, log", "drop p1",
                     "brain sync: reindex after rebase",
                     "brain sync: reindex after rebase" + TRAILER,
                     "brain transfer: content of a v19 store (41 pages, 13 raw files, "
                     "2 renamed to neutral IDs)"):
            with self.subTest(text=text):
                self.assertFalse(b.is_generated_message(text))
        self.assertFalse(hasattr(b, "msg_reindex_after_rebase"))
        self.assertFalse(hasattr(b, "msg_transfer"))


class Skew(SandboxCase):
    """The skew guard judges the highest stamp of HEAD, the index and the
    working file, so removing or garbling one copy cannot hide another; a
    commit that would leave a stamped store unstamped is refused."""

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "s"
        self.store.mkdir()
        patcher = mock.patch.dict(os.environ, {"BRAIN_DIR": str(self.store)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.b = load_brain()

    def stamps(self, head, staged, working):
        """HEAD's stamp (an int or None), the staged and working stamp texts
        (None: absent; `StagedTreeError`: the index cannot be read)."""
        b = self.b

        def staged_text(relp):
            if staged is b.StagedTreeError:
                raise b.StagedTreeError("simulated")
            return staged
        b._head_store_version = lambda: head
        b._staged_text = staged_text
        f = self.store / ".brain-version"
        if working is None:
            f.unlink(missing_ok=True)
        else:
            f.write_text(working, encoding="utf-8")

    def test_the_guard_judges_the_highest_of_head_index_and_working_stamp(self):
        b = self.b
        cases = [
            ("all current", 22, "22\n", "22\n", 22),
            ("a newer staged stamp", 22, "99\n", "22\n", 99),
            ("a newer working stamp", 22, "22\n", "99\n", 99),
            ("the stamp gone everywhere but HEAD", 99, None, None, 99),
            ("a garbled stamp hides nothing", 99, "v99\n", "v99\n", 99),
            ("an unreadable index counts the other two", 22, b.StagedTreeError, "21\n", 22),
            ("never stamped", None, None, None, None),
        ]
        for name, head, staged, working, want in cases:
            with self.subTest(name):
                self.stamps(head, staged, working)
                self.assertEqual(b._visible_store_version(), want)
        with self.subTest("the refusal"):
            for store_v, cli_v in ((None, 20), (19, 20), (20, 20)):
                self.assertIsNone(b._skew_error(store_v, cli_v))
            self.assertEqual(b._skew_error(99, 20),
                             "store v99 is newer than this CLI (v20): rebuild before committing")

    def test_a_commit_may_not_drop_a_stamp(self):
        b = self.b
        for name, head, staged, refused in (("deleted", 22, None, True),
                                            ("garbled", 22, "v20x\n", True),
                                            ("kept", 22, "22\n", False),
                                            ("an older stamp kept", 22, "21\n", False),
                                            ("never stamped", None, None, False)):
            with self.subTest(name):
                self.stamps(head, staged, "22\n")
                err = b._stamp_drop_error()
                if refused:
                    self.assertTrue(err.startswith(
                        f".brain-version: the commit would drop the store's stamp (HEAD has "
                        f"v{head}): restore it (git -C "), err)
                else:
                    self.assertIsNone(err)


class PathRefusals(SandboxCase):
    """The path arguments `brain commit` refuses before it classifies or
    stages anything (where each path form resolves: test_fast_paths)."""

    def test_the_whole_store_and_outside_it_are_refused_with_the_reason(self):
        store = self.sb.root / "s"
        (store / "projects").mkdir(parents=True)
        elsewhere = self.sb.root / "elsewhere"
        elsewhere.mkdir()
        cases = [(".", store, ". is the whole store — name the files to commit"),
                 ("..", store / "projects", ".. is the whole store — name the files to commit"),
                 ("./x.md", elsewhere, f"./x.md is outside {store.resolve()}"),
                 ("../x.md", store, f"../x.md is outside {store.resolve()}")]
        with mock.patch.dict(os.environ, {"BRAIN_DIR": str(store)}):
            b = load_brain()
            for raw, cwd, why in cases:
                with self.subTest(raw=raw, cwd=cwd.name):
                    with contextlib.redirect_stderr(io.StringIO()) as err, \
                            self.assertRaises(SystemExit):
                        b._store_relpath(raw, cwd)
                    self.assertIn(why, err.getvalue())


if __name__ == "__main__":
    unittest.main()
