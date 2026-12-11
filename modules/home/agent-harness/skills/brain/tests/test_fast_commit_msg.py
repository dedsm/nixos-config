"""Generated commit messages and the GENERATED_MESSAGES exemption (fast tier: pure
functions, no git). The writers' own messages are round-tripped through the
regexes here and, for the ones git records, in test_slow_sync.py."""

from __future__ import annotations

import unittest

from fixture import SandboxCase, load_brain

TRAILER = "\n\nBrain-Mechanical: true"


class CommitMessage(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def msg(self, paths, log=False):
        return self.b._commit_message(paths, log)

    def test_one_bucket(self):
        self.assertEqual(self.msg(["projects/p1.md"]), "projects: 1 file")
        self.assertEqual(self.msg(["projects/p1.md", "projects/p2.md"]), "projects: 2 files")

    def test_buckets_in_fixed_order_joined_by_semicolons(self):
        got = self.msg(["projects/p1.md", "goals/g1.md", "resources/r1.md", "resources/r2.md"])
        self.assertEqual(got, "goals: 1 file; projects: 1 file; resources: 2 files")

    def test_log_suffix_and_log_only(self):
        self.assertEqual(self.msg(["resources/a.md", "resources/b.md"], log=True),
                         "resources: 2 files, log")
        self.assertEqual(self.msg([], log=True), "log")
        # log.md as a staged path is the log entry, not a root-level file
        self.assertEqual(self.msg(["log.md"]), "log")
        self.assertEqual(self.msg(["log.md", "projects/p1.md"]), "projects: 1 file, log")

    def test_modules_are_their_own_bucket_after_the_pages(self):
        self.assertEqual(self.msg(["modules/a.toml", "modules/b.toml"]), "modules: 2 files")
        self.assertEqual(self.msg(["modules/a.toml", "resources/x.md", "log.md"]),
                         "resources: 1 file; modules: 1 file, log")
        self.assertEqual(self.msg(["modules/a.toml", "AGENTS.md"]),
                         "modules: 1 file; store: 1 file")

    def test_root_level_and_foreign_directories_count_as_store(self):
        self.assertEqual(self.msg([".brain-version"]), "store: 1 file")
        self.assertEqual(self.msg(["AGENTS.md", ".agents/rules/x.md"]), "store: 2 files")

    def test_no_page_name_in_any_message(self):
        got = self.msg(["projects/pat-doe-review.md", "areas/sam-roe.md"], log=True)
        self.assertNotIn("pat", got)
        self.assertNotIn("sam", got)

    def test_nothing_staged_is_an_error(self):
        with self.assertRaises(ValueError):
            self.msg([])


class GeneratedMessages(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def full(self, text):
        return any(rx.fullmatch(text) for rx in self.b.GENERATED_MESSAGES)

    def test_every_bucket_form_matches(self):
        for bucket in self.b.MESSAGE_BUCKETS:
            for text in (self.b._commit_message([f"{bucket}/x.md"], False),
                         self.b._commit_message([f"{bucket}/x.md", f"{bucket}/y.md"], True)):
                with self.subTest(text=text):
                    self.assertTrue(self.full(text))
        self.assertTrue(self.full(self.b._commit_message(["README.md"], False)))
        self.assertTrue(self.full(self.b._commit_message([], True)))
        self.assertTrue(self.full("goals: 1 file; projects: 3 files; mocs: 12 files, log"))
        self.assertTrue(self.full("modules: 4 files"))
        self.assertTrue(self.full("projects: 1 file; modules: 1 file, log"))

    def test_fixed_forms_match_with_and_without_trailer(self):
        b = self.b
        forms = [
            b.msg_stamp(20),
            b.msg_refresh(19, 20),
            b.msg_refresh(None, 20),
            b.msg_rotate_log(150),
        ]
        for text in forms:
            for variant in (text, text + TRAILER, text + TRAILER + "\n"):
                with self.subTest(text=variant):
                    self.assertTrue(self.full(variant))

    def test_the_writers_forms_are_the_documented_ones(self):
        b = self.b
        self.assertEqual(b.msg_stamp(20), "brain sync: stamp v20")
        self.assertEqual(b.msg_refresh(19, 20), "brain sync: mechanical refresh (v19 → v20)")
        self.assertEqual(b.msg_rotate_log(3), "brain rotate-log: 3 entries")

    def test_the_removed_forms_are_not_generated(self):
        """Two forms were removed before they were ever released (no automatic
        merge, no transfer verb): neither matches, with or without the trailer."""
        for text in ("brain sync: reindex after rebase",
                     "brain transfer: content of a v19 store (41 pages, 13 raw files, "
                     "2 renamed to neutral IDs)"):
            for variant in (text, text + TRAILER):
                with self.subTest(text=variant):
                    self.assertFalse(self.full(variant))
        self.assertFalse(hasattr(self.b, "msg_reindex_after_rebase"))
        self.assertFalse(hasattr(self.b, "msg_transfer"))

    def test_free_text_never_matches(self):
        for text in ("meeting with pat-doe", "projects: 1 file about pat-doe",
                     "pat-doe: 1 file", "projects: x files", "projects: 1 file, logs",
                     "brain sync: stamp v20 for pat-doe", "projects: 1 file\n\nsome notes",
                     "projects: 1 file" + TRAILER + "\nextra", "brain sync: stamp v",
                     "", "log, log"):
            with self.subTest(text=text):
                self.assertFalse(self.full(text))

    def test_is_generated_message(self):
        self.assertTrue(self.b.is_generated_message("projects: 1 file"))
        self.assertFalse(self.b.is_generated_message("drop p1"))


class Skew(SandboxCase):
    def test_skew_message(self):
        b = load_brain()
        self.assertIsNone(b._skew_error(None, 20))
        self.assertIsNone(b._skew_error(19, 20))
        self.assertIsNone(b._skew_error(20, 20))
        self.assertEqual(b._skew_error(99, 20),
                         "store v99 is newer than this CLI (v20): rebuild before committing")


if __name__ == "__main__":
    unittest.main()
