"""Slow tier: sync, the staged-tree lints (links, claims) and the generated
messages the writers produce, against real git history."""

from __future__ import annotations

import unittest

from fixture import SandboxCase, git_dates, load_brain, require_tools, tclock

CLI = load_brain().TEMPLATE_VERSION
DAY = "2026-12-09"
DRAFT = ("---\ntitle: Draft\nkind: project\nstatus: active\ncreated: 2026-12-09\n"
         "updated: 2026-12-09\n---\n")


class StoreCase(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp2")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, cwd=None, extra=None):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})}, cwd=cwd)

    def ok(self, *args, **kw):
        r = self.b(*args, **kw)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def git(self, *args, check=True):
        return self.sb.git(self.store, *args, extra=self.env, check=check)

    def count(self) -> int:
        return int(self.git("rev-list", "--count", "HEAD").stdout)

    def old_stamp(self):
        (self.store / ".brain-version").write_text(f"{CLI - 1}\n", encoding="utf-8")
        self.ok("commit", "-m", "old stamp", ".brain-version")

    def status(self) -> str:
        return self.git("status", "--porcelain").stdout


class StagedLinkLint(StoreCase):
    def make_linked_pair(self):
        self.ok("new", "area", "ua")
        self.ok("new", "goal", "ug", "--parent", "ua")      # both untracked; ug links ua

    def test_untracked_pages_linking_each_other_do_not_block_an_unrelated_commit(self):
        self.make_linked_pair()
        self.ok("new", "project", "p4")
        r = self.b("commit", "-m", "p4", "projects/p4.md")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_working_index_listing_them_does_not_block_either(self):
        self.make_linked_pair()
        self.ok("reindex")                      # the working index.md now lists both
        self.assertIn("ug", (self.store / "index.md").read_text(encoding="utf-8"))
        self.ok("new", "project", "p4")
        r = self.b("commit", "-m", "p4", "projects/p4.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("ug", self.git("show", "HEAD:index.md").stdout)

    def test_a_staged_page_linking_to_an_unstaged_one_still_fails(self):
        self.make_linked_pair()
        n = self.count()
        r = self.b("commit", "-m", "ug", "goals/ug.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("broken link [[ua]]", r.stderr)
        self.assertEqual(self.count(), n)

    def test_both_staged_passes(self):
        self.make_linked_pair()
        r = self.b("commit", "-m", "both", "areas/ua.md", "goals/ug.md")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_staged_deletion_that_breaks_a_committed_link_fails(self):
        self.make_linked_pair()
        self.ok("commit", "-m", "both", "areas/ua.md", "goals/ug.md")
        (self.store / "areas" / "ua.md").unlink()
        r = self.b("commit", "-m", "drop ua", "areas/ua.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("broken link [[ua]]", r.stderr)

    def failing_smudge(self):
        """A required smudge filter that fails, on every goal page: what a
        locked git-crypt store looks like to a checkout of the index."""
        for k, v in (("smudge", "false"), ("clean", "cat"), ("required", "true")):
            self.git("config", f"filter.bad.{k}", v)
        (self.store / ".git" / "info").mkdir(exist_ok=True)
        (self.store / ".git" / "info" / "attributes").write_text("goals/*.md filter=bad\n",
                                                                encoding="utf-8")

    def test_an_unreadable_staged_tree_fails_the_gate(self):
        self.make_linked_pair()
        self.failing_smudge()
        self.git("add", "goals/ug.md")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("cannot read the staged tree", r.stderr)

    def test_no_plaintext_copy_is_left_in_the_git_dir(self):
        self.make_linked_pair()
        self.git("add", "goals/ug.md")
        self.b("check", "--staged")
        self.assertEqual(list((self.store / ".git").glob("brain-pages-*")), [])


class StagedClaims(StoreCase):
    def test_claims_check_ignores_an_unstaged_conflicting_edit(self):
        self.ok("new", "project", "pa", "--status", "active")
        self.ok("new", "project", "pb", "--status", "active")
        self.ok("commit", "-m", "two", "projects/pa.md", "projects/pb.md")
        pa = self.store / "projects" / "pa.md"
        pb = self.store / "projects" / "pb.md"
        pa.write_text(pa.read_text(encoding="utf-8").replace(
            "---\n", "---\nrepos: [~/code/example]\n", 1), encoding="utf-8")
        self.ok("commit", "-m", "claim", "projects/pa.md")
        # another session's unsaved edit: the same claim on a second page
        pb.write_text(pb.read_text(encoding="utf-8").replace(
            "---\n", "---\nrepos: [~/code/example]\n", 1), encoding="utf-8")
        self.ok("new", "project", "pc")
        r = self.b("commit", "-m", "pc", "projects/pc.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        # staging the conflicting edit does fail
        r = self.b("commit", "-m", "pb", "projects/pb.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("is claimed by", r.stderr)


class Sync(StoreCase):
    def test_sync_leaves_an_untracked_draft_untouched_and_unstaged(self):
        draft = self.store / "projects" / "draft.md"
        draft.write_text(DRAFT, encoding="utf-8")
        before = draft.read_bytes()
        self.old_stamp()
        self.ok("sync")
        self.assertEqual(draft.read_bytes(), before)
        self.assertEqual(self.git("ls-files", "projects/draft.md").stdout, "")
        self.assertEqual(self.status(), "?? projects/draft.md\n")
        self.assertEqual((self.store / ".brain-version").read_text(encoding="utf-8").strip(), str(CLI))

    def test_sync_with_template_changes_and_a_draft(self):
        (self.store / "AGENTS.md").unlink()
        self.ok("commit", "-m", "lose the manual", "AGENTS.md")
        draft = self.store / "projects" / "draft.md"
        draft.write_text(DRAFT, encoding="utf-8")
        before = draft.read_bytes()
        self.ok("sync")
        self.assertTrue((self.store / "AGENTS.md").is_file())
        self.assertEqual(draft.read_bytes(), before)
        self.assertEqual(self.git("ls-files", "projects/draft.md").stdout, "")
        self.assertNotIn("draft", self.git("show", "HEAD:index.md").stdout)
        self.assertEqual(self.status(), "?? projects/draft.md\n")

    def test_sync_twice_is_a_no_op(self):
        self.old_stamp()
        (self.store / "projects" / "draft.md").write_text(DRAFT, encoding="utf-8")
        self.ok("sync")
        n, head = self.count(), self.git("rev-parse", "HEAD").stdout
        r = self.ok("sync")
        self.assertEqual(self.count(), n)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)
        self.assertEqual(self.status(), "?? projects/draft.md\n")
        self.assertIn("nothing to do", r.stdout)

    def test_sync_normalizes_a_tracked_page_only(self):
        self.ok("new", "project", "tracked", "--status", "active")
        self.ok("commit", "-m", "tracked", "projects/tracked.md")
        tracked = self.store / "projects" / "tracked.md"
        tracked.write_text(tracked.read_text(encoding="utf-8").replace(
            "status: active", "status: in-progress"), encoding="utf-8")
        self.git("add", "projects/tracked.md")
        self.git("commit", "-q", "--no-verify", "-m", "drifted")   # drift that predates the gate
        (self.store / "projects" / "draft.md").write_text(
            DRAFT.replace("status: active", "status: in-progress"), encoding="utf-8")
        self.ok("sync")
        self.assertIn("status: active", self.git("show", "HEAD:projects/tracked.md").stdout)
        self.assertIn("status: in-progress",
                      (self.store / "projects" / "draft.md").read_text(encoding="utf-8"))

    def test_sync_refuses_without_the_hooks(self):
        (self.store / ".git" / "hooks" / "pre-commit").unlink()
        r = self.b("sync")
        self.assertEqual(r.returncode, 1)
        self.assertIn("commit gate not installed: run `brain hooks --install`", r.stderr)

    def test_sync_refuses_a_newer_store(self):
        (self.store / ".brain-version").write_text("99\n", encoding="utf-8")
        r = self.b("sync")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ahead of cli", r.stderr)

    def test_every_sync_message_is_a_generated_one_with_the_trailer(self):
        b = load_brain()
        (self.store / "AGENTS.md").unlink()
        (self.store / ".brain-version").write_text(f"{CLI - 1}\n", encoding="utf-8")
        self.ok("commit", "-m", "setup", "AGENTS.md", ".brain-version")
        before = self.count()
        self.ok("sync")
        subjects = self.git("log", f"-{self.count() - before}", "--format=%B%x00").stdout
        messages = [m.strip() for m in subjects.split("\0") if m.strip()]
        self.assertEqual(len(messages), 2, messages)
        for m in messages:
            with self.subTest(message=m):
                self.assertTrue(b.is_generated_message(m), m)
                self.assertTrue(m.endswith("\n\nBrain-Mechanical: true"), m)
        self.assertIn(f"brain sync: stamp v{CLI}", messages[0])
        self.assertIn(f"brain sync: mechanical refresh (v{CLI - 1} → v{CLI})", messages[1])


if __name__ == "__main__":
    unittest.main()
