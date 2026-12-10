"""Slow tier: `brain commit` on a real store: path classification, the
version-skew guard and the generated message."""

from __future__ import annotations

import unittest

from fixture import SandboxCase, git_dates, load_brain, require_tools, tclock

DAY = "2026-12-09"
CLI = load_brain().TEMPLATE_VERSION     # the stamp every fixture store carries


class CommitCase(SandboxCase):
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
        return self.sb.git(self.store, *args, check=check)

    def count(self) -> int:
        return int(self.git("rev-list", "--count", "HEAD").stdout)

    def tracked(self, path) -> bool:
        return bool(self.git("ls-files", path).stdout.strip())

    def new_committed(self, kind, slug, bucket=None):
        self.ok("new", kind, slug, "--status", "active")
        bucket = bucket or {"project": "projects", "goal": "goals", "area": "areas",
                            "resource": "resources"}[kind]
        self.ok("commit", "-m", f"add {slug}", f"{bucket}/{slug}.md")
        return f"{bucket}/{slug}.md"

    def subject(self) -> str:
        return self.git("log", "-1", "--format=%s").stdout.strip()


class Paths(CommitCase):
    def test_git_rm_then_commit_relative(self):
        p = self.new_committed("project", "p1")
        self.git("rm", "-q", p)
        self.ok("commit", "-m", "drop", p)
        self.assertFalse(self.tracked(p))

    def test_git_rm_then_commit_absolute(self):
        p = self.new_committed("project", "p1")
        self.git("rm", "-q", p)
        self.ok("commit", "-m", "drop", str(self.store / p))
        self.assertFalse(self.tracked(p))

    def test_git_rm_alongside_a_path_that_changed(self):
        gone = self.new_committed("project", "p1")
        kept = self.new_committed("project", "p2")
        self.git("rm", "-q", gone)
        self.ok("set", "p2", "summary", "changed")
        self.ok("commit", "-m", "both", gone, kept)
        self.assertFalse(self.tracked(gone))
        self.assertEqual(self.git("status", "--porcelain").stdout, "")

    def test_plain_rm_then_commit(self):
        p = self.new_committed("project", "p1")
        (self.store / p).unlink()
        self.ok("commit", "-m", "drop", p)
        self.assertFalse(self.tracked(p))

    def test_brain_mv_then_commit_both_paths(self):
        p = self.new_committed("project", "p1")
        self.ok("mv", "p1", "archive/p1")
        self.ok("commit", "-m", "archive p1", p, "archive/p1.md")
        self.assertFalse(self.tracked(p))
        self.assertTrue(self.tracked("archive/p1.md"))

    def test_path_deleted_in_an_earlier_commit_errors(self):
        p = self.new_committed("project", "p1")
        self.git("rm", "-q", p)
        self.ok("commit", "-m", "drop", p)
        n = self.count()
        r = self.b("commit", "-m", "again", p)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no such path in the working tree, the index or HEAD", r.stderr)
        self.assertEqual(self.count(), n)

    def test_typo_errors_before_anything_is_staged(self):
        self.ok("new", "project", "p2")
        n = self.count()
        r = self.b("commit", "-m", "x", "projects/p2.md", "projects/nope.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("projects/nope.md: no such path in the working tree, the index or HEAD",
                      r.stderr)
        self.assertEqual(self.count(), n)
        self.assertEqual(self.git("diff", "--cached", "--name-only").stdout, "")

    def test_dot_slash_from_a_subdirectory(self):
        self.ok("new", "project", "p3")
        r = self.b("commit", "-m", "p3", "./p3.md", cwd=self.store / "projects")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.tracked("projects/p3.md"))

    def test_store_relative_path_from_outside_the_store(self):
        elsewhere = self.sb.root / "elsewhere"
        elsewhere.mkdir()
        self.ok("new", "project", "p2")
        r = self.b("commit", "-m", "p2", "projects/p2.md", cwd=elsewhere)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.tracked("projects/p2.md"))

    def test_a_dot_slash_path_must_land_in_the_store(self):
        elsewhere = self.sb.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "x.md").write_text("x", encoding="utf-8")
        r = self.b("commit", "-m", "x", "./x.md", cwd=elsewhere)
        self.assertEqual(r.returncode, 1)
        self.assertIn("is outside", r.stderr)
        r = self.b("commit", "-m", "x", "../x.md", cwd=self.store)
        self.assertEqual(r.returncode, 1)
        self.assertIn("is outside", r.stderr)

    def test_a_directory_path_covers_its_staged_files(self):
        self.ok("new", "project", "p2")
        self.ok("new", "project", "p3")
        r = self.b("commit", "-m", "both", "projects")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.tracked("projects/p2.md"))
        self.assertTrue(self.tracked("projects/p3.md"))


class VersionSkew(CommitCase):
    def stage_version(self, v):
        (self.store / ".brain-version").write_text(f"{v}\n", encoding="utf-8")
        self.git("add", ".brain-version")

    def test_check_staged_refuses_a_newer_store(self):
        self.stage_version(99)
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"store v99 is newer than this CLI (v{CLI}): rebuild before committing",
                      r.stderr)

    def test_the_hook_blocks_a_plain_git_commit(self):
        self.stage_version(99)
        r = self.sb.git(self.store, "commit", "-m", "x", extra=self.env, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("store v99 is newer than this CLI", r.stderr)

    def test_brain_commit_refuses(self):
        self.ok("new", "project", "p2")
        (self.store / ".brain-version").write_text("99\n", encoding="utf-8")
        n = self.count()
        r = self.b("commit", "-m", "p2", "projects/p2.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"store v99 is newer than this CLI (v{CLI}): rebuild before committing",
                      r.stderr)
        self.assertEqual(self.count(), n)
        self.assertEqual(self.git("diff", "--cached", "--name-only").stdout, "")

    def commit_stamp(self, v):
        self.stage_version(v)
        self.git("commit", "-q", "--no-verify", "-m", "store: 1 file")

    def test_deleting_the_stamp_does_not_bypass_the_guard(self):
        self.commit_stamp(99)
        self.ok("new", "project", "p2")
        self.git("add", "projects/p2.md")
        self.git("rm", "-q", ".brain-version")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(f"store v99 is newer than this CLI (v{CLI}): rebuild before committing",
                      r.stderr)

    def test_a_garbled_stamp_does_not_bypass_the_guard(self):
        self.commit_stamp(99)
        self.ok("new", "project", "p2")
        (self.store / ".brain-version").write_text("v99\n", encoding="utf-8")
        self.git("add", ".brain-version", "projects/p2.md")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("store v99 is newer than this CLI", r.stderr)

    def test_brain_commit_refuses_with_the_stamp_gone_everywhere_but_head(self):
        self.commit_stamp(99)
        self.ok("new", "project", "p2")
        self.git("rm", "-q", ".brain-version")
        n = self.count()
        r = self.b("commit", "-m", "p2", "projects/p2.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("store v99 is newer than this CLI", r.stderr)
        self.assertEqual(self.count(), n)

    def test_a_current_stamp_cannot_be_deleted(self):
        self.git("rm", "-q", ".brain-version")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(f".brain-version: the commit would drop the store's stamp (HEAD has v{CLI})",
                      r.stderr)

    def test_a_current_stamp_cannot_be_garbled(self):
        self.stage_version("v20x")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(f".brain-version: the commit would drop the store's stamp (HEAD has v{CLI})",
                      r.stderr)

    def test_an_older_store_keeps_its_note(self):
        self.stage_version(CLI - 1)
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"note: store is v{CLI - 1}, CLI expects v{CLI}", r.stderr)

    def test_a_current_store_is_quiet(self):
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("newer", r.stderr)


class GeneratedMessage(CommitCase):
    def msg(self):
        return self.git("log", "-1", "--format=%B").stdout.strip()

    def test_one_bucket(self):
        self.ok("new", "project", "p1")
        self.ok("commit", "projects/p1.md")
        self.assertEqual(self.subject(), "projects: 1 file")

    def test_two_buckets(self):
        self.ok("new", "project", "p1")
        self.ok("new", "goal", "g1")
        self.ok("commit", "projects/p1.md", "goals/g1.md")
        self.assertEqual(self.subject(), "goals: 1 file; projects: 1 file")

    def test_root_files_count_as_store(self):
        (self.store / "README.md").write_text("changed\n", encoding="utf-8")
        self.ok("commit", "README.md")
        self.assertEqual(self.subject(), "store: 1 file")

    def test_log_only_and_log_suffix(self):
        self.ok("commit", "--log", "did a thing")
        self.assertEqual(self.subject(), "log")
        self.ok("new", "resource", "r1")
        self.ok("new", "resource", "r2")
        self.ok("commit", "--log", "added two", "resources/r1.md", "resources/r2.md")
        self.assertEqual(self.subject(), "resources: 2 files, log")
        self.assertIn(f"- {DAY} — added two", self.git("show", "HEAD:log.md").stdout)

    def test_log_md_as_a_path_is_the_log_part(self):
        self.ok("log", "typed by hand")
        self.ok("new", "project", "p1")
        self.ok("commit", "projects/p1.md", "log.md")
        self.assertEqual(self.subject(), "projects: 1 file, log")

    def test_explicit_message_is_kept(self):
        self.ok("new", "project", "p1")
        self.ok("commit", "-m", "my words", "projects/p1.md")
        self.assertEqual(self.subject(), "my words")

    def test_generated_messages_full_match(self):
        b = __import__("fixture").load_brain()
        self.ok("new", "project", "p1")
        self.ok("commit", "projects/p1.md")
        self.assertTrue(b.is_generated_message(self.msg()))


if __name__ == "__main__":
    unittest.main()
