"""Slow tier: sync (the v21 -> v22 bump, what it never touches, the ways it
stops short) and the staged-tree lints (links, claims), against real git
history."""

from __future__ import annotations

import json
import re
import unittest

from fixture import (TEMPLATES, SandboxCase, budget, git_dates, load_brain, require_tools, tclock,
                     tree_bytes)

CLI = load_brain().TEMPLATE_VERSION
DAY = "2026-12-09"
TRAILER = "\n\nBrain-Mechanical: true"
GATE = "commit gate not installed: run `brain hooks --install`"
# An untracked draft whose status a sync would normalise if it touched it.
DRAFT = ("---\ntitle: Draft\nkind: project\nstatus: in-progress\ncreated: 2026-12-09\n"
         "updated: 2026-12-09\n---\n")
V21_INBOX = ("# Inbox\n\nUnprocessed captures. Compile into pages, then delete the line.\n\n"
             "- 2026-12-01 09:30 — look into the backup schedule\n"
             "- 2026-12-01 10:15 — re: [[kept]] — ask when the first review is\n"
             "- 2026-12-01 10:15 — re: [[kept]] — ask when the first review is\n"
             "- hand written, no stamp\n"
             "- 2026-12-02 08:00 — re: [[nowhere]] — a \"quoted\" note: with a colon\n")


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

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").stdout.strip()

    def status(self) -> str:
        return self.git("status", "--porcelain").stdout

    def write(self, rel, text):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def commit_unchecked(self, *paths):
        """Stage `paths` and commit them without the gate: what a store made
        before a rule, or by an older CLI, already holds."""
        self.git("add", "-A", "--", *paths)
        self.git("commit", "-q", "--no-verify", "-m", "store: 1 file")

    def v21_files(self):
        """The files a v21 CLI left: one inbox file, an older manual, stamped 21."""
        self.write("raw/inbox.md", V21_INBOX)
        agents = self.store / "AGENTS.md"
        agents.write_text(agents.read_text(encoding="utf-8").replace(
            "brain-template v22", "brain-template v21"), encoding="utf-8")
        self.write(".brain-version", "21\n")
        return ["raw/inbox.md", "AGENTS.md", ".brain-version"]


class StagedLints(StoreCase):
    """The link lint and the claims check as the commit gate runs them: on the
    staged tree, so another session's untracked or unstaged pages neither
    block a commit nor satisfy a link (the same lint on the working tree, and
    its health token: test_fast_gate)."""

    def refused(self, step, *paths, why):
        n = self.count()
        r = self.b("commit", *paths)
        self.assertEqual(r.returncode, 1, f"{step}: {r.stdout}{r.stderr}")
        self.assertIn(why, r.stderr, step)
        self.assertEqual(self.count(), n, step)
        self.git("reset", "-q")             # the refused paths stay staged for a retry
        return r

    def linking(self, slug, link):
        self.ok("new", "project", slug)
        p = self.store / "projects" / f"{slug}.md"
        p.write_text(p.read_text(encoding="utf-8") + f"\nsee {link}\n", encoding="utf-8")
        return f"projects/{slug}.md"

    @budget(14, "two commits through the real gate and the hooks (about 1 s each over git-crypt), five refused ones (each a gate run) and two working-tree checks")
    def test_the_link_and_claims_gates_judge_the_staged_tree(self):
        with self.subTest("ignored markdown is not a page"):
            # In a git store the universe is what git sees: a file ignored through
            # info/exclude (a store's own ignore lines live there since v20)
            # reserves no slug and satisfies no link, like tmp/.
            self.write(".git/info/exclude", "drafts/\n")
            for rel in ("drafts/how.md", "drafts/old/how.md"):
                self.write(rel, "---\ntitle: How\n---\n")
            rel = self.linking("l3", "[[how]]")
            r = self.b("check")
            self.assertEqual(r.returncode, 1)
            self.assertIn(f"error: {rel}: broken link [[how]] — no such page", r.stderr)
            self.assertNotIn("drafts/", r.stderr)
            self.ok("new", "resource", "how")
            r = self.b("check")
            self.assertEqual(r.returncode, 0, r.stderr)
        for rel, kind in (("projects/dup.md", "project"), ("areas/dup.md", "area")):
            self.write(rel, f"---\ntitle: Dup\nkind: {kind}\nstatus: planned\nowner: me\n"
                            f"created: {DAY}\nupdated: {DAY}\n---\n")
        self.ok("new", "project", "pa", "--status", "active")
        self.ok("new", "project", "pb", "--status", "active")
        claim = "---\nrepos: [~/code/example]\n"
        pa, pb = self.store / "projects" / "pa.md", self.store / "projects" / "pb.md"
        pa.write_text(pa.read_text(encoding="utf-8").replace("---\n", claim, 1), encoding="utf-8")
        self.ok("new", "area", "ua")
        self.ok("new", "goal", "ug", "--parent", "ua")      # both untracked; ug links ua
        self.ok("new", "project", "p4")
        self.ok("reindex")                      # the working index.md now lists both
        self.assertIn("ug", (self.store / "index.md").read_text(encoding="utf-8"))
        with self.subTest("untracked pages and a working index listing them block nothing"):
            self.ok("commit", "projects/dup.md", "areas/dup.md", "projects/pa.md",
                    "projects/pb.md", "projects/p4.md")
            self.assertNotIn("ug", self.git("show", "--textconv", "HEAD:index.md").stdout)
        # another session's unsaved edit: pa's claim on a second page
        pb.write_text(pb.read_text(encoding="utf-8").replace("---\n", claim, 1), encoding="utf-8")
        with self.subTest("a staged page linking to an unstaged one fails"):
            self.refused("unstaged target", "goals/ug.md", why="broken link [[ua]]")
            self.assertEqual(list((self.store / ".git").glob("brain-pages-*")), [],
                             "the gate left a plaintext copy in the git dir")
        with self.subTest("an ambiguous bare link fails"):
            l1 = self.linking("l1", "[[dup]]")
            self.refused("ambiguous", l1, why=f"error: {l1}: ambiguous link [[dup]] — matches "
                         "areas/dup.md, projects/dup.md; use the path form")
        with self.subTest("a broken path-form link fails"):
            l2 = self.linking("l2", "[[goals/dup]]")
            self.refused("broken path form", l2,
                         why=f"error: {l2}: broken link [[goals/dup]] — no such page")
            (self.store / l2).unlink()
        with self.subTest("both ends staged, and the path form, pass beside an unstaged claim"):
            p = self.store / l1
            p.write_text(p.read_text(encoding="utf-8").replace("[[dup]]", "[[projects/dup]]"),
                         encoding="utf-8")
            n = self.count()
            self.ok("commit", "areas/ua.md", "goals/ug.md", l1)
            self.assertEqual(self.count(), n + 1)
        with self.subTest("staging the conflicting claim fails"):
            self.refused("claim", "projects/pb.md", why="is claimed by")
        with self.subTest("a staged deletion that breaks a committed link fails"):
            (self.store / "areas" / "ua.md").unlink()
            self.refused("deletion", "areas/ua.md", why="broken link [[ua]]")


class Sync(StoreCase):
    @budget(14, "two commits to set the store up, a dry run, a sync (two commits through the real gate over git-crypt), the reads after it and a second no-op sync")
    def test_a_v21_store_syncs_mechanically_to_v22(self):
        """v21 -> v22 is mechanical for a store the branch's CLI made (encrypted,
        unlocked): the manual files come back (edited, deleted, retired),
        `raw/inbox.md` becomes one file per line under `raw/inbox/` (its stamp,
        `re: [[page]] —` prefix and text carried over) and is deleted, a
        tracked page's drift is normalised, the stamp follows, and an untracked
        draft is neither rewritten, staged nor catalogued. A second sync does
        nothing."""
        b = load_brain()
        self.assertEqual(CLI, 22)
        self.ok("new", "project", "kept")
        self.ok("new", "project", "tracked", "--status", "active")
        self.ok("commit", "projects/kept.md", "projects/tracked.md")
        tracked = self.store / "projects" / "tracked.md"
        tracked.write_text(tracked.read_text(encoding="utf-8").replace(
            "status: active", "status: in-progress"), encoding="utf-8")   # drift that predates the gate
        (self.store / "CLAUDE.md").unlink()
        stale = self.write(".agents/rules/retired-topic.md", "# retired\n")
        self.commit_unchecked(*self.v21_files(), "projects/tracked.md", "CLAUDE.md",
                              ".agents/rules/retired-topic.md")
        draft = self.write("projects/draft.md", DRAFT)
        before = draft.read_bytes()
        n = self.count()
        with self.subTest("a dry run names the inbox move and changes nothing"):
            r = self.ok("sync", "--dry-run")
            self.assertIn("inbox    raw/inbox.md → raw/inbox/", r.stdout)
            self.assertTrue((self.store / "raw" / "inbox.md").is_file())
            self.assertEqual((self.count(), self.status()), (n, "?? projects/draft.md\n"))
        r = self.ok("sync")
        with self.subTest("the refresh and the stamp, two mechanical commits"):
            self.assertIn("stamped v22", r.stdout)
            self.assertEqual((self.store / ".brain-version").read_text(encoding="utf-8"), "22\n")
            self.assertEqual(self.count(), n + 2)
            self.assertEqual(self.git("log", "-2", "--format=%s").stdout.splitlines(),
                             ["brain sync: stamp v22",
                              "brain sync: mechanical refresh (v21 → v22)"])
            for m in self.git("log", "-2", "--format=%B%x00").stdout.split("\0"):
                if m.strip():
                    self.assertTrue(b.is_generated_message(m.strip()), m)
                    self.assertTrue(m.strip().endswith(TRAILER), m)
        changed = self.git("show", "--name-status", "--format=", "HEAD~1", "HEAD").stdout.split("\n")
        with self.subTest("the manual files are the template's"):
            for name in ("AGENTS.md", "CLAUDE.md"):
                self.assertEqual((self.store / name).read_bytes(), (TEMPLATES / name).read_bytes(),
                                 name)
            self.assertFalse(stale.exists())
            self.assertEqual(self.git("ls-files", ".agents/rules/retired-topic.md").stdout, "")
            self.assertIn("D\t.agents/rules/retired-topic.md", changed)
        with self.subTest("a sync changes no page but the drifted tracked one"):
            pages = [p for p in changed
                     if re.match(r"\w\t(areas|goals|projects|resources|archive|modules)/", p)]
            self.assertEqual(pages, ["M\tprojects/tracked.md"])
            self.assertIn("status: active",
                          self.git("show", "--textconv", "HEAD:projects/tracked.md").stdout)
        with self.subTest("the untracked draft is untouched, unstaged and uncatalogued"):
            self.assertEqual(draft.read_bytes(), before)
            self.assertEqual(self.status(), "?? projects/draft.md\n")
            self.assertNotIn("draft", self.git("show", "--textconv", "HEAD:index.md").stdout)
        with self.subTest("every inbox line became one file"):
            self.assertIn("D\traw/inbox.md", changed)
            self.assertFalse((self.store / "raw" / "inbox.md").exists())
            # the repeated line, same minute, is one capture
            entries = json.loads(self.ok("inbox", "--json").stdout)["entries"]
            self.assertEqual(
                [(e["stamp"], e["text"], [a["stem"] for a in e["about"]]) for e in entries],
                [("2026-12-01 09:30", "look into the backup schedule", []),
                 ("2026-12-01 10:15", "ask when the first review is", ["kept"]),
                 ("2026-12-02 08:00", 'a "quoted" note: with a colon', []),
                 ("2026-12-09 12:00", "hand written, no stamp", [])])     # the clock's
            self.assertTrue(all(e["committed"] for e in entries))
            first = (self.store / entries[1]["path"]).read_text(encoding="utf-8")
            self.assertEqual(first, '---\ncaptured: 2026-12-01 10:15\nabout: "[[kept]]"\n---\n'
                                    "ask when the first review is\n")
            self.assertRegex(entries[1]["path"], r"^raw/inbox/2026-12-01-1015-e-[0-9a-f]{8}\.md$")
        with self.subTest("a second sync is a no-op"):
            head = self.head()
            r = self.ok("sync")
            self.assertIn("nothing to do", r.stdout)
            self.assertEqual((self.count(), self.head()), (n + 2, head),
                             r.stdout + self.git("log", "-1", "--stat").stdout)
            self.assertEqual(self.status(), "?? projects/draft.md\n")
        with self.subTest("a carried-over `re:` naming no page is a warning"):
            draft.unlink()                  # its status is not one `check` accepts
            r = self.b("check")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("`about` [[nowhere]] names no single page", r.stderr)
            (nowhere,) = (self.store / "raw" / "inbox").glob("2026-12-02-0800-e-*.md")
            self.assertIn('about: "[[nowhere]]"\n', nowhere.read_text(encoding="utf-8"))

    @budget(5, "a commit to set the store up and a sync (one commit) through the real gate over git-crypt")
    def test_an_untracked_inbox_file_is_left_alone_and_the_sync_still_runs(self):
        self.assertFalse((self.store / "modules").exists(), "init creates no modules folder")
        self.write("raw/inbox.md", V21_INBOX)          # untracked
        self.write(".brain-version", f"{CLI - 1}\n")
        self.ok("commit", ".brain-version")
        r = self.ok("sync")
        self.assertIn("stamped v22", r.stdout)
        self.assertEqual((self.store / "raw" / "inbox.md").read_text(encoding="utf-8"), V21_INBOX)
        self.assertFalse((self.store / "raw" / "inbox").exists())
        self.assertEqual(self.status(), "?? raw/inbox.md\n")

    @budget(10, "a commit without the gate, a sync the gate refuses, the fix committed through the gate and a sync (two commits), over git-crypt")
    def test_a_refused_sync_puts_the_store_back_and_a_second_one_runs_after_the_fix(self):
        self.ok("new", "project", "kept")
        broken = self.write("projects/broken.md", "---\ntitle: Broken\nkind: project\n"
                                                  "status: active\n---\nbody\n")   # no created/updated
        self.commit_unchecked(*self.v21_files(), "projects/kept.md", "projects/broken.md")
        head, n = self.head(), self.count()
        r = self.b("sync")
        with self.subTest("refused, and the store is as it was"):
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("brain: mechanical commit failed (pre-commit gate?), and the store is as "
                          "it was", r.stderr)
            self.assertIn("projects/broken.md", r.stderr)
            self.assertNotIn("stamped", r.stdout)
            self.assertEqual((self.head(), self.count(), self.status()), (head, n, ""))
            self.assertTrue((self.store / "raw" / "inbox.md").is_file())
            self.assertFalse((self.store / "raw" / "inbox").exists())
        with self.subTest("after the fix it runs"):
            broken.write_text("---\ntitle: Broken\nkind: project\nstatus: active\ncreated: "
                              "2026-12-01\nupdated: 2026-12-01\n---\nbody\n", encoding="utf-8")
            self.ok("commit", "projects/broken.md")
            r = self.ok("sync")
            self.assertIn("stamped v22", r.stdout)
            self.assertFalse((self.store / "raw" / "inbox.md").exists())

    @budget(4, "four refused syncs (two stores) and a commit without the gate, over git-crypt")
    def test_each_refusal_writes_nothing(self):
        def refused(step, why, store=None):
            store = store or self.store
            before = (self.sb.git(store, "rev-parse", "HEAD").stdout, tree_bytes(store))
            r = self.b("sync", extra={"BRAIN_DIR": str(store)})
            self.assertEqual(r.returncode, 1, f"{step}: {r.stdout}{r.stderr}")
            self.assertIn(why, r.stderr, step)
            self.assertEqual((self.sb.git(store, "rev-parse", "HEAD").stdout, tree_bytes(store)),
                             before, f"{step}: the refused sync changed the store")
            return r
        with self.subTest("without the hooks"):
            pre = self.store / ".git" / "hooks" / "pre-commit"
            pre.rename(pre.with_name("pre-commit.off"))
            refused("no hooks", GATE)
            pre.with_name("pre-commit.off").rename(pre)
        with self.subTest("a store newer than the CLI"):
            self.write(".brain-version", "99\n")
            refused("newer", "ahead of cli")
            self.git("checkout", "--", ".brain-version")
        with self.subTest("an unstamped store is refreshed but not stamped"):
            self.git("rm", "-q", ".brain-version")
            self.git("commit", "-q", "--no-verify", "-m", "store: 1 file")    # predates the gate
            r = refused("unstamped", "NOT stamped — judgment migration(s) pending; finish via "
                        "/brain --sync, then `brain version --stamp`:\nthe store has never been "
                        "stamped — its schema state is unknown")
            self.assertEqual(r.stdout, "mechanical phase: nothing to do\n")
            self.assertFalse((self.store / ".brain-version").exists())
            self.assertEqual(self.status(), "")
        with self.subTest("a plain store, with a remedy that names no procedure or file"):
            plain = self.sb.mkstore("v19", plain=True)
            r = refused("plain", "this store is not encrypted: create an encrypted store with "
                        "`brain init` and copy its content in", store=plain)
            self.assertNotRegex(r.stderr, r"(?i)moving a store|\.agents/rules|\.md")
            self.assertEqual(plain.joinpath(".brain-version").read_text(encoding="utf-8"), "19\n")


if __name__ == "__main__":
    unittest.main()
