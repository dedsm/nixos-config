"""Slow tier: `brain commit` on a real store: path classification, its
refusals, the version-skew guard and the generated message. The pure parts
(the message forms, the guard's choice of stamp, the path refusals) are
test_fast_commit_msg's."""

from __future__ import annotations

import unittest

from fixture import SandboxCase, budget, git_dates, load_brain, require_tools, tclock

DAY = "2026-12-09"
CLI = load_brain().TEMPLATE_VERSION     # the stamp every fixture store carries
NEWER = f"store v99 is newer than this CLI (v{CLI}): rebuild before committing"
DROP = f".brain-version: the commit would drop the store's stamp (HEAD has v{CLI})"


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

    def staged(self) -> str:
        return self.git("diff", "--cached", "--name-only").stdout

    def state(self):
        """HEAD, the index and the working tree's status: what a refusal leaves as it was."""
        return (self.git("rev-parse", "HEAD").stdout, self.staged(),
                self.git("status", "--porcelain").stdout)

    def subject(self) -> str:
        return self.git("log", "-1", "--format=%s").stdout.strip()

    def refused(self, *args, why, cwd=None):
        """`brain commit ARGS` exits 1 with `why`, and leaves HEAD, the index and the tree."""
        before = self.state()
        r = self.b("commit", *args, cwd=cwd)
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        self.assertIn(why, r.stderr)
        self.assertEqual(self.state(), before, "the refusal changed the store")
        return r


class Paths(CommitCase):
    @budget(6.5, "two commits through the real gate and the hooks (about 1 s each over git-crypt), then a refused one")
    def test_every_kind_of_path_in_one_commit(self):
        """`git rm` (relative and absolute), a plain `rm`, `brain mv` (both
        paths) and a changed page, from a subdirectory with `./`, in one
        commit; then a path that commit deleted is a typo."""
        slugs = ("p1", "p2", "p3", "p4", "p5")
        for slug in slugs:
            self.ok("new", "project", slug, "--status", "active")
        with self.subTest("a directory path covers its files"):
            self.ok("commit", "projects")
            self.assertTrue(all(self.tracked(f"projects/{s}.md") for s in slugs))
        self.git("rm", "-q", "projects/p1.md", "projects/p2.md")
        (self.store / "projects" / "p3.md").unlink()
        self.ok("mv", "p4", "archive/p4")
        self.ok("set", "p5", "summary", "changed")
        n = self.count()
        # bare relative paths are store-relative whatever the cwd; `./` is the cwd's
        self.ok("commit", "projects/p1.md", self.store / "projects" / "p2.md", "projects/p3.md",
                "projects/p4.md", "archive/p4.md", "./p5.md", cwd=self.store / "projects")
        for path, kept in (("projects/p1.md", False), ("projects/p2.md", False),
                           ("projects/p3.md", False), ("projects/p4.md", False),
                           ("archive/p4.md", True), ("projects/p5.md", True)):
            with self.subTest(path=path):
                self.assertEqual(self.tracked(path), kept)
        # nothing left behind (`brain mv` rewrote the working index.md, which the
        # hook leaves alone: the commit's own index.md is regenerated from the staged tree)
        left = [ln for ln in self.git("status", "--porcelain").stdout.splitlines()
                if ln[3:] != "index.md"]
        self.assertEqual((self.count(), left), (n + 1, []))
        self.assertIn("changed", self.git("show", "--textconv", "HEAD:projects/p5.md").stdout)
        with self.subTest("a path deleted in an earlier commit is no path"):
            self.refused("projects/p1.md",
                         why="projects/p1.md: no such path in the working tree, the index or HEAD")


class Refusals(CommitCase):
    """Each refusal: exit 1, the reason, and nothing committed, staged or
    changed that was not before (the outside-a-repository one is
    test_fast_gate's; the whole store and paths outside it are
    test_fast_commit_msg's)."""

    @budget(3, "five refused `brain commit`s and the git reads around each, on one store")
    def test_each_refusal_leaves_head_index_and_tree(self):
        self.ok("new", "project", "mine")
        with self.subTest("a typo refuses before anything is staged"):
            self.refused("projects/mine.md", "projects/nope.md",
                         why="projects/nope.md: no such path in the working tree, the index or HEAD")
        with self.subTest("nothing to commit"):
            self.refused("PERSONAL.md", why="nothing to commit — none of the given paths changed")
        with self.subTest("log.md and --log together"):
            self.ok("log", "typed by hand")
            log = (self.store / "log.md").read_bytes()
            self.refused("--log", "and this too", "log.md", why="pass log.md OR --log, not both")
            self.assertEqual((self.store / "log.md").read_bytes(), log)
        with self.subTest("a free-text -m (G6) refuses before anything is staged"):
            before = self.state()
            self.assertG6Refused(self.b("commit", "-m", "my words", "projects/mine.md"))
            self.assertEqual(self.state(), before)
        with self.subTest("another session's staged change stays staged"):
            self.ok("new", "project", "theirs")
            self.git("add", "projects/theirs.md")
            r = self.refused("projects/mine.md", why="other changes are already staged — most "
                             "likely another session's, so they are not yours to commit:\n"
                             "  projects/theirs.md\nLeave them alone")
            self.assertNotIn("projects/mine.md", r.stderr)
            self.assertEqual(self.staged(), "projects/theirs.md\n")


class VersionSkew(CommitCase):
    """The guard on a real store (which copy of the stamp it judges, and the
    stamp-drop rule's cases, are test_fast_commit_msg.Skew's): the gate, the
    hook under a plain `git commit` and `brain commit` all refuse a store
    newer than the CLI, and a commit that drops a current stamp."""

    def stage_version(self, v):
        (self.store / ".brain-version").write_text(f"{v}\n", encoding="utf-8")
        self.git("add", ".brain-version")

    def check_staged(self, step, code, why):
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, code, f"{step}: {r.stderr}")
        self.assertIn(why, r.stderr, step)
        return r

    @budget(3.6, "seven gate runs over git-crypt's decrypting reads, one through a plain `git commit` and its hooks; nothing is committed")
    def test_the_gate_judges_the_staged_stamp(self):
        with self.subTest("a current store is quiet"):
            r = self.b("check", "--staged")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("newer", r.stderr)
            self.assertNotIn("note: store", r.stderr)
        with self.subTest("an older store keeps its note"):
            self.stage_version(CLI - 1)
            self.check_staged("older", 0, f"note: store is v{CLI - 1}, CLI expects v{CLI}")
        with self.subTest("a newer store is refused"):
            self.stage_version(99)
            self.check_staged("newer", 1, NEWER)
        with self.subTest("the hook blocks a plain git commit"):
            n = self.count()
            r = self.sb.git(self.store, "commit", "-m", "store: 1 file", extra=self.env,
                            check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(NEWER, r.stderr)
            self.assertEqual(self.count(), n)
        with self.subTest("brain commit refuses a newer working stamp"):
            self.git("restore", "--staged", ".brain-version")
            self.ok("new", "project", "p2")
            self.refused("projects/p2.md", why=NEWER)
        with self.subTest("a current stamp cannot be garbled"):
            self.stage_version("v20x")
            self.check_staged("garbled", 1, DROP)
        with self.subTest("a current stamp cannot be deleted"):
            self.git("rm", "-q", "--cached", ".brain-version")
            self.check_staged("deleted", 1, DROP)

    @budget(2, "a commit without the hooks, then gate runs and a refused `brain commit` over git-crypt")
    def test_a_committed_newer_stamp_cannot_be_hidden(self):
        """With v99 in HEAD, deleting the stamp from the index and the tree does
        not get a commit past the guard."""
        self.stage_version(99)
        self.git("commit", "-q", "--no-verify", "-m", "store: 1 file")
        self.ok("new", "project", "p2")
        self.git("rm", "-q", ".brain-version")
        with self.subTest("brain commit"):
            self.refused("projects/p2.md", why=NEWER)
        with self.subTest("the gate"):
            self.git("add", "projects/p2.md")
            self.check_staged("stamp gone but in HEAD", 1, NEWER)


class GeneratedMessage(CommitCase):
    """What `brain commit` writes without -m, a full match of the generated
    grammar (each form: test_fast_commit_msg), and a generated `-m` kept as
    given (a free-text one is refused: Refusals)."""

    @budget(4.5, "two commits through the real gate and the hooks (about 1 s each over git-crypt)")
    def test_the_generated_message_and_a_generated_m_end_to_end(self):
        b = load_brain()
        for kind, slug in (("project", "p1"), ("goal", "g1"), ("resource", "r1")):
            self.ok("new", kind, slug)
        self.ok("commit", "--log", "added three", "projects/p1.md", "goals/g1.md",
                "resources/r1.md")
        self.assertEqual(self.subject(), "goals: 1 file; projects: 1 file; resources: 1 file, log")
        self.assertTrue(b.is_generated_message(self.git("log", "-1", "--format=%B").stdout.strip()))
        self.assertIn(f"- {DAY} — added three",
                      self.git("show", "--textconv", "HEAD:log.md").stdout)
        (self.store / "README.md").write_text("changed\n", encoding="utf-8")
        self.ok("commit", "-m", "store: 1 file", "README.md")
        self.assertEqual(self.git("log", "-1", "--format=%B").stdout.strip(), "store: 1 file")


if __name__ == "__main__":
    unittest.main()
