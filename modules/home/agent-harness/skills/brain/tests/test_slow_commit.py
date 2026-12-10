"""Slow tier: `brain commit` on a real store: path classification, the
version-skew guard and the generated message."""

from __future__ import annotations

import unittest

from fixture import SandboxCase, budget, git_dates, load_brain, require_tools, tclock

DAY = "2026-12-09"
CLI = load_brain().TEMPLATE_VERSION     # the stamp every fixture store carries


@budget(3, "each test commits through the real gate and the hooks (about 1 s a commit over git-crypt: the CLI, its clean filter on add, the pre-commit reindex and check with their decrypting reads, the commit-msg and post-commit hooks)")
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
        self.ok("commit", f"{bucket}/{slug}.md")
        return f"{bucket}/{slug}.md"

    def subject(self) -> str:
        return self.git("log", "-1", "--format=%s").stdout.strip()


class Paths(CommitCase):
    def test_git_rm_then_commit_relative(self):
        p = self.new_committed("project", "p1")
        self.git("rm", "-q", p)
        self.ok("commit", p)
        self.assertFalse(self.tracked(p))

    def test_git_rm_then_commit_absolute(self):
        p = self.new_committed("project", "p1")
        self.git("rm", "-q", p)
        self.ok("commit", str(self.store / p))
        self.assertFalse(self.tracked(p))

    @budget(4.5, "three commits through the real gate and the hooks (about 1 s each over git-crypt): two pages, then both together")
    def test_git_rm_alongside_a_path_that_changed(self):
        gone = self.new_committed("project", "p1")
        kept = self.new_committed("project", "p2")
        self.git("rm", "-q", gone)
        self.ok("set", "p2", "summary", "changed")
        self.ok("commit", gone, kept)
        self.assertFalse(self.tracked(gone))
        self.assertEqual(self.git("status", "--porcelain").stdout, "")

    def test_plain_rm_then_commit(self):
        p = self.new_committed("project", "p1")
        (self.store / p).unlink()
        self.ok("commit", p)
        self.assertFalse(self.tracked(p))

    def test_brain_mv_then_commit_both_paths(self):
        p = self.new_committed("project", "p1")
        self.ok("mv", "p1", "archive/p1")
        self.ok("commit", p, "archive/p1.md")
        self.assertFalse(self.tracked(p))
        self.assertTrue(self.tracked("archive/p1.md"))

    def test_path_deleted_in_an_earlier_commit_errors(self):
        p = self.new_committed("project", "p1")
        self.git("rm", "-q", p)
        self.ok("commit", p)
        n = self.count()
        r = self.b("commit", p)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no such path in the working tree, the index or HEAD", r.stderr)
        self.assertEqual(self.count(), n)

    def test_typo_errors_before_anything_is_staged(self):
        self.ok("new", "project", "p2")
        n = self.count()
        r = self.b("commit", "projects/p2.md", "projects/nope.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("projects/nope.md: no such path in the working tree, the index or HEAD",
                      r.stderr)
        self.assertEqual(self.count(), n)
        self.assertEqual(self.git("diff", "--cached", "--name-only").stdout, "")

    def test_dot_slash_from_a_subdirectory(self):
        self.ok("new", "project", "p3")
        r = self.b("commit", "./p3.md", cwd=self.store / "projects")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.tracked("projects/p3.md"))

    def test_store_relative_path_from_outside_the_store(self):
        elsewhere = self.sb.root / "elsewhere"
        elsewhere.mkdir()
        self.ok("new", "project", "p2")
        r = self.b("commit", "projects/p2.md", cwd=elsewhere)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.tracked("projects/p2.md"))

    def test_a_dot_slash_path_must_land_in_the_store(self):
        elsewhere = self.sb.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "x.md").write_text("x", encoding="utf-8")
        r = self.b("commit", "./x.md", cwd=elsewhere)
        self.assertEqual(r.returncode, 1)
        self.assertIn("is outside", r.stderr)
        r = self.b("commit", "../x.md", cwd=self.store)
        self.assertEqual(r.returncode, 1)
        self.assertIn("is outside", r.stderr)

    def test_a_directory_path_covers_its_staged_files(self):
        self.ok("new", "project", "p2")
        self.ok("new", "project", "p3")
        r = self.b("commit", "projects")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.tracked("projects/p2.md"))
        self.assertTrue(self.tracked("projects/p3.md"))


class Refusals(CommitCase):
    """Each refusal: exit 1, the reason, and nothing committed or staged that
    was not before (the outside-a-repository one is test_fast_gate's)."""

    def state(self):
        return (self.git("rev-parse", "HEAD").stdout,
                self.git("diff", "--cached", "--name-only").stdout,
                self.git("status", "--porcelain").stdout)

    def refused(self, *args, why, cwd=None):
        before = self.state()
        r = self.b("commit", *args, cwd=cwd)
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        self.assertIn(why, r.stderr)
        self.assertEqual(self.state(), before)
        return r

    def test_another_sessions_staged_change_stays_staged_and_nothing_commits(self):
        self.ok("new", "project", "mine")
        self.ok("new", "project", "theirs")
        self.git("add", "projects/theirs.md")
        r = self.refused("projects/mine.md", why="other changes are already staged — most "
                         "likely another session's, so they are not yours to commit:\n"
                         "  projects/theirs.md\nLeave them alone")
        self.assertNotIn("projects/mine.md", r.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only").stdout,
                         "projects/theirs.md\n")

    def test_nothing_to_commit(self):
        self.ok("new", "project", "p1")
        self.ok("commit", "projects/p1.md")
        self.refused("projects/p1.md", why="nothing to commit — none of the given paths changed")

    def test_log_md_and_log_together(self):
        self.ok("log", "typed by hand")
        log = (self.store / "log.md").read_bytes()
        self.refused("--log", "and this too", "log.md", why="pass log.md OR --log, not both")
        self.assertEqual((self.store / "log.md").read_bytes(), log)

    def test_dot_is_the_whole_store(self):
        self.ok("new", "project", "p1")
        for cwd in (self.store, self.store / "projects"):
            arg = "." if cwd == self.store else ".."
            self.refused(arg, cwd=cwd, why=f"{arg} is the whole store — name the files to commit")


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
        r = self.sb.git(self.store, "commit", "-m", "store: 1 file", extra=self.env, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("store v99 is newer than this CLI", r.stderr)

    def test_brain_commit_refuses(self):
        self.ok("new", "project", "p2")
        (self.store / ".brain-version").write_text("99\n", encoding="utf-8")
        n = self.count()
        r = self.b("commit", "projects/p2.md")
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
        r = self.b("commit", "projects/p2.md")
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
    """The message forms themselves are test_fast_commit_msg's; here, one pass
    end to end: what `brain commit` writes without -m, each a full match of
    the generated grammar, and an explicit message kept as given."""

    @budget(10, "six commits (about 1 s each over git-crypt), one per generated form, in one test instead of six")
    def test_the_generated_forms_end_to_end(self):
        b = load_brain()

        def committed(*args, subject):
            self.ok("commit", *args)
            self.assertEqual(self.subject(), subject)
            self.assertTrue(b.is_generated_message(
                self.git("log", "-1", "--format=%B").stdout.strip()), subject)

        self.ok("new", "project", "p1")
        committed("projects/p1.md", subject="projects: 1 file")
        self.ok("new", "project", "p2")
        self.ok("new", "goal", "g1")
        committed("projects/p2.md", "goals/g1.md", subject="goals: 1 file; projects: 1 file")
        (self.store / "README.md").write_text("changed\n", encoding="utf-8")
        committed("README.md", subject="store: 1 file")
        committed("--log", "did a thing", subject="log")
        self.ok("new", "resource", "r1")
        self.ok("new", "resource", "r2")
        committed("--log", "added two", "resources/r1.md", "resources/r2.md",
                  subject="resources: 2 files, log")
        self.assertIn(f"- {DAY} — added two", self.git("show", "--textconv", "HEAD:log.md").stdout)
        self.ok("log", "typed by hand")
        self.ok("new", "project", "p3")
        committed("projects/p3.md", "log.md", subject="projects: 1 file, log")

    def test_an_explicit_message_is_kept_only_when_generated(self):
        """G6: `-m` with free text is refused before anything is staged; a
        generated form is kept as given."""
        self.ok("new", "project", "p1")
        n = self.count()
        self.assertG6Refused(self.b("commit", "-m", "my words", "projects/p1.md"))
        self.assertEqual((self.count(), self.git("diff", "--cached", "--name-only").stdout),
                         (n, ""))
        self.ok("commit", "-m", "store: 1 file", "projects/p1.md")
        self.assertEqual(self.subject(), "store: 1 file")


if __name__ == "__main__":
    unittest.main()
