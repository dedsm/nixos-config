"""Slow tier: sync, the staged-tree lints (links, claims) and the generated
messages the writers produce, against real git history."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from fixture import SandboxCase, TEMPLATES, budget, git_dates, load_brain, require_tools, tclock

CLI = load_brain().TEMPLATE_VERSION
DAY = "2026-12-09"
DRAFT = ("---\ntitle: Draft\nkind: project\nstatus: active\ncreated: 2026-12-09\n"
         "updated: 2026-12-09\n---\n")


@budget(4, "a test commits through the real gate and the hooks (about 1 s a commit over git-crypt: the CLI, its clean filter on add, the pre-commit reindex and check with their decrypting reads, the commit-msg and post-commit hooks), or syncs (up to two commits)")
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
        self.ok("commit", ".brain-version")

    def status(self) -> str:
        return self.git("status", "--porcelain").stdout


class StagedLinkLint(StoreCase):
    def make_linked_pair(self):
        self.ok("new", "area", "ua")
        self.ok("new", "goal", "ug", "--parent", "ua")      # both untracked; ug links ua

    def test_untracked_pages_linking_each_other_do_not_block_an_unrelated_commit(self):
        self.make_linked_pair()
        self.ok("new", "project", "p4")
        r = self.b("commit", "projects/p4.md")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_working_index_listing_them_does_not_block_either(self):
        self.make_linked_pair()
        self.ok("reindex")                      # the working index.md now lists both
        self.assertIn("ug", (self.store / "index.md").read_text(encoding="utf-8"))
        self.ok("new", "project", "p4")
        r = self.b("commit", "projects/p4.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("ug", self.git("show", "--textconv", "HEAD:index.md").stdout)

    def test_a_staged_page_linking_to_an_unstaged_one_still_fails(self):
        self.make_linked_pair()
        n = self.count()
        r = self.b("commit", "goals/ug.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("broken link [[ua]]", r.stderr)
        self.assertEqual(self.count(), n)

    def test_both_staged_passes(self):
        self.make_linked_pair()
        r = self.b("commit", "areas/ua.md", "goals/ug.md")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_staged_deletion_that_breaks_a_committed_link_fails(self):
        self.make_linked_pair()
        self.ok("commit", "areas/ua.md", "goals/ug.md")
        (self.store / "areas" / "ua.md").unlink()
        r = self.b("commit", "areas/ua.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("broken link [[ua]]", r.stderr)

    def test_a_filter_swapped_in_info_attributes_fails_the_gate(self):
        """A second filter on the goal pages (v19's way to make the staged tree
        unreadable): G5 refuses the source, G2 the plaintext it staged. The
        unreadable staged tree itself is test_slow_encryption.GateFailsClosed."""
        self.make_linked_pair()
        for k, v in (("smudge", "false"), ("clean", "cat"), ("required", "true")):
            self.git("config", f"filter.bad.{k}", v)
        (self.store / ".git" / "info").mkdir(exist_ok=True)
        (self.store / ".git" / "info" / "attributes").write_text("goals/*.md filter=bad\n",
                                                                encoding="utf-8")
        self.git("add", "goals/ug.md")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("goals/ug.md: staged in plaintext", r.stderr)
        self.assertIn("info/attributes holds an attribute line", r.stderr)

    def test_no_plaintext_copy_is_left_in_the_git_dir(self):
        self.make_linked_pair()
        self.git("add", "goals/ug.md")
        self.b("check", "--staged")
        self.assertEqual(list((self.store / ".git").glob("brain-pages-*")), [])


class StagedClaims(StoreCase):
    @budget(5.5, "four commits through the real gate and the hooks (about 1 s each over git-crypt), the last refused")
    def test_claims_check_ignores_an_unstaged_conflicting_edit(self):
        self.ok("new", "project", "pa", "--status", "active")
        self.ok("new", "project", "pb", "--status", "active")
        self.ok("commit", "projects/pa.md", "projects/pb.md")
        pa = self.store / "projects" / "pa.md"
        pb = self.store / "projects" / "pb.md"
        pa.write_text(pa.read_text(encoding="utf-8").replace(
            "---\n", "---\nrepos: [~/code/example]\n", 1), encoding="utf-8")
        self.ok("commit", "projects/pa.md")
        # another session's unsaved edit: the same claim on a second page
        pb.write_text(pb.read_text(encoding="utf-8").replace(
            "---\n", "---\nrepos: [~/code/example]\n", 1), encoding="utf-8")
        self.ok("new", "project", "pc")
        r = self.b("commit", "projects/pc.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        # staging the conflicting edit does fail
        r = self.b("commit", "projects/pb.md")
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
        self.ok("commit", "AGENTS.md")
        draft = self.store / "projects" / "draft.md"
        draft.write_text(DRAFT, encoding="utf-8")
        before = draft.read_bytes()
        self.ok("sync")
        self.assertTrue((self.store / "AGENTS.md").is_file())
        self.assertEqual(draft.read_bytes(), before)
        self.assertEqual(self.git("ls-files", "projects/draft.md").stdout, "")
        self.assertNotIn("draft", self.git("show", "--textconv", "HEAD:index.md").stdout)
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
        self.ok("commit", "projects/tracked.md")
        tracked = self.store / "projects" / "tracked.md"
        tracked.write_text(tracked.read_text(encoding="utf-8").replace(
            "status: active", "status: in-progress"), encoding="utf-8")
        self.git("add", "projects/tracked.md")
        self.git("commit", "-q", "--no-verify", "-m", "store: 1 file")   # drift that predates the gate
        (self.store / "projects" / "draft.md").write_text(
            DRAFT.replace("status: active", "status: in-progress"), encoding="utf-8")
        self.ok("sync")
        self.assertIn("status: active", self.git("show", "--textconv", "HEAD:projects/tracked.md").stdout)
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
        self.ok("commit", "AGENTS.md", ".brain-version")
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


class SyncMigrations(StoreCase):
    """What sync's mechanical phase does to the manual, each change in one
    mechanical commit, and the two ways it stops short."""

    TRAILER = "\n\nBrain-Mechanical: true"

    def head(self):
        return self.git("rev-parse", "HEAD").stdout.strip()

    def last_commit(self):
        """(message, {path: status letter}) of HEAD."""
        body = self.git("log", "-1", "--format=%B").stdout.strip()
        files = dict(reversed(ln.split("\t", 1)) for ln in
                     self.git("show", "--name-status", "--format=", "HEAD").stdout.splitlines()
                     if ln)
        return body, files

    def test_an_edited_manual_file_is_replaced_with_the_template_bytes(self):
        tpl = (self.store / "AGENTS.md").read_bytes()
        (self.store / "AGENTS.md").write_bytes(tpl + b"\nmy own rule\n")
        self.ok("commit", "AGENTS.md")
        n = self.count()
        r = self.ok("sync")
        self.assertIn("committed mechanical refresh: 1 template action(s)", r.stdout)
        self.assertEqual((self.store / "AGENTS.md").read_bytes(), tpl)
        self.assertEqual(self.count(), n + 1)
        body, files = self.last_commit()
        self.assertTrue(body.endswith(self.TRAILER), body)
        self.assertEqual(files, {"AGENTS.md": "M", "log.md": "M"})
        self.assertEqual(self.status(), "")

    def test_a_stale_file_in_a_manual_directory_is_removed(self):
        stale = self.store / ".agents" / "rules" / "retired-topic.md"
        stale.write_text("# retired\n", encoding="utf-8")
        self.ok("commit", ".agents/rules/retired-topic.md")
        n = self.count()
        r = self.ok("sync")
        self.assertIn("committed mechanical refresh: 1 template action(s)", r.stdout)
        self.assertFalse(stale.exists())
        self.assertEqual(self.git("ls-files", ".agents/rules/retired-topic.md").stdout, "")
        self.assertEqual(self.count(), n + 1)
        body, files = self.last_commit()
        self.assertTrue(body.endswith(self.TRAILER), body)
        self.assertEqual(files, {".agents/rules/retired-topic.md": "D", "log.md": "M"})

    def test_a_mechanical_commit_the_gate_refuses_exits_one_and_commits_nothing(self):
        (self.store / "AGENTS.md").write_text("edited\n", encoding="utf-8")
        (self.store / "projects" / "bad.md").write_text(
            "---\ntitle: Bad\nkind: project\nstatus: sideways\n---\n", encoding="utf-8")
        self.git("add", "AGENTS.md", "projects/bad.md")
        self.git("commit", "-q", "--no-verify", "-m", "store: 2 files")   # predates the gate
        head, n = self.head(), self.count()
        r = self.b("sync")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("brain: mechanical commit failed (pre-commit gate?), and the store is as it "
                      "was", r.stderr)
        self.assertIn("projects/bad.md", r.stderr)
        self.assertEqual((self.head(), self.count()), (head, n))
        self.assertEqual(self.git("status", "--porcelain").stdout, "")   # nothing left staged
        self.assertNotIn("stamped", r.stdout)

    def test_an_unstamped_store_is_refreshed_but_not_stamped(self):
        self.git("rm", "-q", ".brain-version")
        self.git("commit", "-q", "--no-verify", "-m", "store: 1 file")    # predates the gate
        n = self.count()
        r = self.b("sync")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NOT stamped — judgment migration(s) pending; finish via /brain --sync, "
                      "then `brain version --stamp`:\nthe store has never been stamped — its "
                      "schema state is unknown", r.stderr)
        self.assertEqual(r.stdout, "mechanical phase: nothing to do\n")
        self.assertFalse((self.store / ".brain-version").exists())
        self.assertEqual(self.git("ls-files", ".brain-version").stdout, "")
        self.assertEqual(self.count(), n)
        self.assertEqual(self.status(), "")


class V22Bump(StoreCase):
    """v21 -> v22 is mechanical for a store the branch's CLI made (encrypted, unlocked): the
    manual files come back, `raw/inbox.md` becomes one file per line under `raw/inbox/` (its
    stamp, `re: [[page]] —` prefix and text carried over) and is deleted, the stamp follows, and
    no page changes. A never-encrypted store is refused and pointed at the shipped manual."""

    V21_INBOX = ("# Inbox\n\nUnprocessed captures. Compile into pages, then delete the line.\n\n"
                 "- 2026-12-01 09:30 — look into the backup schedule\n"
                 "- 2026-12-01 10:15 — re: [[kept]] — ask when the first review is\n"
                 "- 2026-12-01 10:15 — re: [[kept]] — ask when the first review is\n"
                 "- hand written, no stamp\n"
                 "- 2026-12-02 08:00 — re: [[nowhere]] — a \"quoted\" note: with a colon\n")

    def v21_store(self):
        """The store as a v21 CLI left it: one inbox file, an older manual, stamped 21."""
        self.ok("new", "project", "kept")
        self.ok("commit", "projects/kept.md")
        (self.store / "raw" / "inbox.md").write_text(self.V21_INBOX, encoding="utf-8")
        agents = self.store / "AGENTS.md"
        agents.write_text(agents.read_text(encoding="utf-8").replace(
            "brain-template v22", "brain-template v21"), encoding="utf-8")
        (self.store / ".brain-version").write_text("21\n", encoding="utf-8")
        self.ok("commit", "raw/inbox.md", "AGENTS.md", ".brain-version")

    @budget(14, "two commits to set the store up, a sync (two commits) and a second no-op sync, all through the real gate over git-crypt")
    def test_a_store_stamped_21_syncs_mechanically_to_22(self):
        b = load_brain()
        self.assertEqual(CLI, 22)
        self.v21_store()
        n = self.count()
        r = self.ok("sync")
        self.assertIn("stamped v22", r.stdout)
        self.assertEqual((self.store / ".brain-version").read_text(encoding="utf-8"), "22\n")
        self.assertIn("brain-template v22", (self.store / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertEqual(self.status(), "")
        self.assertEqual(self.count(), n + 2)
        subjects = self.git("log", "-2", "--format=%s").stdout.splitlines()
        self.assertEqual(subjects, ["brain sync: stamp v22",
                                    "brain sync: mechanical refresh (v21 \u2192 v22)"])
        for m in self.git("log", "-2", "--format=%B%x00").stdout.split("\0"):
            if m.strip():
                self.assertTrue(b.is_generated_message(m.strip()), m)
                self.assertTrue(m.strip().endswith("\n\nBrain-Mechanical: true"), m)
        changed = self.git("show", "--name-status", "--format=", "HEAD~1", "HEAD").stdout.split("\n")
        self.assertIn("D\traw/inbox.md", changed)
        self.assertFalse((self.store / "raw" / "inbox.md").exists())
        pages = [p for p in changed if re.match(r"\w\t(areas|goals|projects|resources|archive|modules)/", p)]
        self.assertEqual(pages, [], "a sync changes no page")
        # every line became one file (the repeated line, same minute, is one capture)
        entries = json.loads(self.ok("inbox", "--json").stdout)["entries"]
        self.assertEqual([(e["stamp"], e["text"], [a["stem"] for a in e["about"]]) for e in entries],
                         [("2026-12-01 09:30", "look into the backup schedule", []),
                          ("2026-12-01 10:15", "ask when the first review is", ["kept"]),
                          ("2026-12-02 08:00", 'a "quoted" note: with a colon', []),
                          ("2026-12-09 12:00", "hand written, no stamp", [])])     # the clock's
        self.assertTrue(all(e["committed"] for e in entries))
        first = (self.store / entries[1]["path"]).read_text(encoding="utf-8")
        self.assertEqual(first, '---\ncaptured: 2026-12-01 10:15\nabout: "[[kept]]"\n---\n'
                                "ask when the first review is\n")
        self.assertRegex(entries[1]["path"], r"^raw/inbox/2026-12-01-1015-e-[0-9a-f]{8}\.md$")
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("`about` [[nowhere]] names no single page", r.stderr)   # a warning
        self.assertIn('about: "[[nowhere]]"\n', (self.store / entries[2]["path"]).read_text(
            encoding="utf-8"))
        r = self.ok("sync")
        self.assertEqual(self.count(), n + 2, r.stdout + self.git("log", "-1", "--stat").stdout)

    def test_a_dry_run_names_the_inbox_move_and_changes_nothing(self):
        self.v21_store()
        r = self.ok("sync", "--dry-run")
        self.assertIn("inbox    raw/inbox.md \u2192 raw/inbox/", r.stdout)
        self.assertTrue((self.store / "raw" / "inbox.md").is_file())
        self.assertEqual(self.status(), "")

    def test_an_uncommitted_inbox_file_is_left_alone_and_the_sync_still_runs(self):
        self.ok("new", "project", "kept")
        self.ok("commit", "projects/kept.md")
        (self.store / "raw" / "inbox.md").write_text(self.V21_INBOX, encoding="utf-8")   # untracked
        self.old_stamp()
        r = self.ok("sync")
        self.assertTrue((self.store / "raw" / "inbox.md").is_file())
        self.assertFalse((self.store / "raw" / "inbox").exists())
        self.assertIn("stamped v22", r.stdout)

    def test_a_refused_sync_puts_the_store_back_and_a_second_one_runs_after_the_fix(self):
        self.v21_store()
        broken = self.store / "projects" / "broken.md"
        broken.write_text("---\ntitle: Broken\nkind: project\nstatus: active\n---\nbody\n",
                          encoding="utf-8")       # no created/updated: the gate refuses it
        self.sb.git(self.store, "add", "projects/broken.md", extra=self.env)
        self.sb.git(self.store, "commit", "-q", "--no-verify", "-m", "projects: 1 file",
                    extra=self.env)
        head = self.sb.git(self.store, "rev-parse", "HEAD", extra=self.env).stdout
        r = self.sb.brain("sync", extra=self.env)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("the store is as it was", r.stderr)
        self.assertEqual(self.status(), "")
        self.assertTrue((self.store / "raw" / "inbox.md").is_file())
        self.assertFalse((self.store / "raw" / "inbox").exists())
        self.assertEqual(self.sb.git(self.store, "rev-parse", "HEAD", extra=self.env).stdout, head)
        broken.write_text("---\ntitle: Broken\nkind: project\nstatus: active\ncreated: "
                          "2026-12-01\nupdated: 2026-12-01\n---\nbody\n", encoding="utf-8")
        self.ok("commit", "projects/broken.md")
        r = self.ok("sync")
        self.assertIn("stamped v22", r.stdout)
        self.assertFalse((self.store / "raw" / "inbox.md").exists())

    def test_init_creates_no_modules_folder_either(self):
        self.assertFalse((self.store / "modules").exists())

    def test_a_plain_store_is_refused_and_the_message_names_a_file_that_exists(self):
        plain = self.sb.mkstore("v19", plain=True)
        env = {**self.env, "BRAIN_DIR": str(plain)}
        head = self.sb.git(plain, "rev-parse", "HEAD").stdout
        r = self.sb.brain("sync", extra=env)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("Moving a store", r.stderr)
        named = re.findall(r"(/\S*/\.agents/rules/[a-z-]+\.md)", r.stderr)
        self.assertEqual(len(named), 1, r.stderr)
        self.assertTrue(Path(named[0]).is_file(), named[0])
        self.assertIn("# Moving a store", Path(named[0]).read_text(encoding="utf-8"))
        self.assertEqual(self.sb.git(plain, "rev-parse", "HEAD").stdout, head)
        self.assertEqual(plain.joinpath(".brain-version").read_text(encoding="utf-8"), "19\n")


class LinkGate(StoreCase):
    """The link lint as the commit gate runs it, on the staged tree (the same
    lint on the working tree, and its health token: test_fast_gate)."""

    def setUp(self):
        super().setUp()
        for rel, kind in (("projects/dup.md", "project"), ("areas/dup.md", "area")):
            (self.store / rel).write_text(
                f"---\ntitle: Dup\nkind: {kind}\nstatus: planned\nowner: me\n"
                f"created: {DAY}\nupdated: {DAY}\n---\n", encoding="utf-8")
        self.ok("commit", "projects/dup.md", "areas/dup.md")

    def linking(self, slug, link):
        self.ok("new", "project", slug)
        p = self.store / "projects" / f"{slug}.md"
        p.write_text(p.read_text(encoding="utf-8") + f"\nsee {link}\n", encoding="utf-8")
        return f"projects/{slug}.md"

    def test_ignored_markdown_is_not_a_page(self):
        """In a git store the universe is what git sees: a file ignored through
        info/exclude (a store's own ignore lines live there since v20) reserves
        no slug and satisfies no link, like tmp/."""
        exclude = self.store / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text("drafts/\n", encoding="utf-8")
        for rel in ("drafts/how.md", "drafts/old/how.md"):
            (self.store / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.store / rel).write_text("---\ntitle: How\n---\n", encoding="utf-8")
        rel = self.linking("l3", "[[how]]")
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"error: {rel}: broken link [[how]] — no such page", r.stderr)
        self.assertNotIn("drafts/", r.stderr)
        self.ok("new", "resource", "how")
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_an_ambiguous_bare_link_fails_and_the_path_form_passes(self):
        rel = self.linking("l1", "[[dup]]")
        n = self.count()
        r = self.b("commit", rel)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"error: {rel}: ambiguous link [[dup]] — matches areas/dup.md, "
                      "projects/dup.md; use the path form", r.stderr)
        self.assertEqual(self.count(), n)
        p = self.store / rel
        p.write_text(p.read_text(encoding="utf-8").replace("[[dup]]", "[[projects/dup]]"),
                     encoding="utf-8")
        self.ok("commit", rel)
        self.assertEqual(self.count(), n + 1)

    def test_a_broken_path_form_link_fails(self):
        rel = self.linking("l2", "[[goals/dup]]")
        n = self.count()
        r = self.b("commit", rel)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"error: {rel}: broken link [[goals/dup]] — no such page", r.stderr)
        self.assertEqual(self.count(), n)


if __name__ == "__main__":
    unittest.main()
