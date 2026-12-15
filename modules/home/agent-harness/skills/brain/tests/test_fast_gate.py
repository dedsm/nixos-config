"""Refusal paths of the gate and of `brain commit` that need no git: a commit
outside a repository, the demotion `check` applies while a migration is
pending, `check`'s whole-page conflict markers, and the link lint as `check`,
`links` and the health token see it. The same lint as the commit gate runs it
(the staged tree) is test_slow_sync.LinkGate; the commit refusals that need
git are test_slow_commit.Refusals."""

from __future__ import annotations

import json
import unittest

from fixture import quiet, tree_bytes
from workload import V, WorkloadCase, fm


class CommitOutsideARepository(WorkloadCase):
    def test_it_refuses_before_touching_anything(self):
        self.put("projects/p1.md", fm("P1"))
        before = tree_bytes(self.store)
        r = self.b("commit", "projects/p1.md")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(quiet(r.stderr), f"brain: {self.store} is not a git repository\n")
        self.assertEqual(tree_bytes(self.store), before)
        self.assertFalse((self.store / ".git").exists())


class PendingMigration(WorkloadCase):
    """An error a pending migration is about (a stale `kind`) is a warning
    marked as deferred until the store is synced, and an error again after; a
    broken link is never deferred."""

    KIND = "projects/k.md: kind 'adr' not in"

    def test_a_stale_kind_is_deferred_until_the_store_is_stamped_current(self):
        self.put("projects/k.md", fm("K", kind="adr"))
        self.put("projects/l.md", fm("L") + "\nsee [[nope]]\n")
        self.put(".brain-version", f"{V - 1}\n")
        r = self.b("check")
        with self.subTest("a stale kind is a deferred warning"):
            self.assertRegex(r.stderr, rf"(?m)^warning: {self.KIND} .*  "
                                       r"\[deferred until the store is synced\]$")
            self.assertNotIn(f"error: {self.KIND}", r.stderr)
        with self.subTest("a broken link is never deferred"):
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("error: projects/l.md: broken link [[nope]] — no such page", r.stderr)
            self.assertIn("brain check: 1 error(s)", r.stderr)
        self.put("projects/l.md", fm("L"))
        self.put(".brain-version", f"{V}\n")
        r = self.b("check")
        with self.subTest("stamped current, the stale kind is an error"):
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stderr, rf"(?m)^error: {self.KIND} ")
            self.assertNotIn("deferred", r.stderr)
            self.assertIn("brain check: 1 error(s)", r.stderr)


class LinkLint(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.put("projects/dup.md", fm("D"))
        self.put("areas/dup.md", fm("D", kind="area"))

    def test_an_ambiguous_or_broken_link_fails_and_the_path_form_passes(self):
        self.put("projects/l.md", fm("L") + "\nsee [[dup]] and [[goals/dup]]\n")
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        with self.subTest("an ambiguous bare link"):
            self.assertIn("error: projects/l.md: ambiguous link [[dup]] — matches areas/dup.md, "
                          "projects/dup.md; use the path form", r.stderr)
        with self.subTest("a broken path-form link"):
            self.assertIn("error: projects/l.md: broken link [[goals/dup]] — no such page",
                          r.stderr)
        with self.subTest("brain links reports them"):
            r = self.b("links")
            self.assertEqual(r.returncode, 1)
            self.assertIn("ambiguous link [[dup]]", r.stdout + r.stderr)
        with self.subTest("the path form passes"):
            self.put("projects/l.md", fm("L") + "\nsee [[projects/dup]] and [[areas/dup|the area]]\n")
            r = self.b("check")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.b("links").returncode, 0)

    def test_scratch_under_tmp_is_not_a_page(self):
        """tmp/ is git-ignored scratch: its markdown reserves no slug, satisfies
        no link, makes none ambiguous, and its content is not checked; a page's
        whole body is (G7 in `brain check`)."""
        self.put("tmp/a/how.md", fm("How"))
        self.put("tmp/b/how.md", fm("How"))
        self.put("tmp/lab/log.md", "<<<<<<< ours\nx\n=======\ny\n>>>>>>> theirs\n")
        self.put("projects/l.md", fm("L") + "\nsee [[how]]\n")
        self.put("projects/m.md", fm("M") + "text\n>>>>>>> theirs\n")
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error: projects/l.md: broken link [[how]] — no such page", r.stderr)
        self.assertNotIn("ambiguous", r.stderr)
        self.assertNotIn("tmp/", r.stderr)
        with self.subTest("a page's marker anywhere in its body is reported"):
            self.assertIn("projects/m.md: unresolved conflict markers", r.stderr)
        self.put("projects/m.md", fm("M"))
        self.put("projects/l.md", fm("L"))
        r = self.b("new", "resource", "how")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.store / "resources/how.md").exists())
        self.put("projects/l.md", fm("L") + "\nsee [[how]]\n")
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_health_token_counts_them(self):
        r = self.b("health", "--no-fetch", "--json")
        self.assertNotIn("links", self.keys(json.loads(r.stdout)))
        self.put("projects/l.md", fm("L") + "\nsee [[dup]], [[goals/dup]] and [[nope]]\n")
        r = self.b("health", "--no-fetch", "--json")
        self.assertEqual(r.returncode, 1, r.stderr)
        (tok,) = [t for t in json.loads(r.stdout)["tokens"] if t["key"] == "links"]
        self.assertEqual((tok["class"], tok["count"]), ("store", 3))
        self.assertEqual(tok["detail"], "3 broken link(s) — run brain links")
        r = self.b("health", "--no-fetch")
        self.assertIn("3 broken link(s) — run brain links", r.stdout)


if __name__ == "__main__":
    unittest.main()
