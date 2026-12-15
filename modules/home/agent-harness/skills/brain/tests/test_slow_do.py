"""Slow tier: `brain do` on a real, encrypted store (design v21 §3.3, lean): the
write set is committed alone with a generated message, another session's
uncommitted work is never written over or committed, and every refusal leaves
the store exactly as it was (HEAD, the index tree, every working file). What
each verb writes into its page is test_fast_plan.py's: the plan is what is
committed."""

from __future__ import annotations

import hashlib
import json
import unittest

import fixture
from fixture import SandboxCase, budget, git_dates, require_tools, tclock, tree_bytes
from workload import SEED_SERIES

DAY = "2026-12-10"
SID = SEED_SERIES
HELD = f"resources/{SID}/2026-12-02-{SID}.md"
DRAFT = "goals/example-goal.md"         # another session's uncommitted edit


def _commit_placeholder(norm):
    """A write document as its golden holds it: the commit id is `<commit>`."""
    if norm["commit"]:
        norm["commit"]["id"] = "<commit>"
    return norm


class DoCase(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp3", variant="full")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, extra=None, store=None, **kw):
        env = {**self.env, **(extra or {})}
        if store is not None:
            env["BRAIN_DIR"] = str(store)
        return self.sb.brain(*args, extra=env, **kw)

    def do(self, *argv, **kw):
        """(exit code, document) of `brain do --json ARGV` (its schema is checked
        by the fixture)."""
        r = self.b("do", "--json", *argv, **kw)
        return r.returncode, json.loads(r.stdout)

    def git(self, *args, store=None):
        return self.sb.git(store or self.store, *args, extra=self.env).stdout

    def put(self, relp, text, store=None):
        p = (store or self.store) / relp
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def read(self, relp):
        return (self.store / relp).read_text(encoding="utf-8")

    def append(self, relp, text):
        self.put(relp, self.read(relp) + text)

    def plant_draft(self):
        """Another session's uncommitted edit to a page no write here touches."""
        self.append(DRAFT, "\nunrelated draft\n")

    def snapshot(self, store=None):
        """Everything a refusal must leave alone: HEAD, the index's tree, every
        working file, the status."""
        store = store or self.store
        working = hashlib.sha1(repr(sorted(tree_bytes(store).items())).encode()).hexdigest()
        return (self.git("rev-parse", "HEAD", store=store), self.git("write-tree", store=store),
                working, self.git("status", "--porcelain", store=store))

    def committed(self):
        """The paths of the last commit."""
        return set(self.git("show", "--name-only", "--format=", "HEAD").split())

    def gpg_program(self, script):
        """Sign every commit with `script` as gpg; the undo."""
        shim = self.sb.root / f"gpg-{hashlib.sha1(script.encode()).hexdigest()[:8]}"
        shim.write_text(script, encoding="utf-8")
        shim.chmod(0o755)
        self.git("config", "gpg.program", str(shim))
        self.git("config", "commit.gpgsign", "true")

        def undo():
            self.git("config", "--unset", "gpg.program")
            self.git("config", "--unset", "commit.gpgsign")
        return undo

    def restoring(self, *relps):
        """The undo that puts back the bytes (and mode) `relps` have now, or
        removes them when they do not exist yet."""
        saved = {}
        for relp in relps:
            p = self.store / relp
            saved[relp] = (p.read_bytes(), p.stat().st_mode) if p.exists() else None

        def undo():
            for relp, data in saved.items():
                p = self.store / relp
                if data is None:
                    p.unlink(missing_ok=True)
                else:
                    p.write_bytes(data[0])
                    p.chmod(data[1])
        return undo


@budget(5, "two commits through the real gate and the hooks (about 1 s a commit over git-crypt: the CLI, its clean filter on add, the pre-commit reindex and check with their decrypting reads, the commit-msg and post-commit hooks), and a refusal")
class Successes(DoCase):
    def test_a_set_commits_exactly_its_write_set_and_never_another_sessions_edit(self):
        self.plant_draft()
        rc, doc = self.do("set", "project-x", "status", "planned")
        with self.subTest("the write set and the regenerated files, with a generated message"):
            self.assertEqual((rc, doc["ok"], doc["verb"]), (0, True, "set"), doc["refusal"])
            self.assertEqual(doc["argv"], ["set", "project-x", "status", "planned"])
            self.assertEqual(doc["paths"], ["projects/project-x.md"])
            self.assertEqual(doc["commit"]["message"], "projects: 1 file")
            self.assertEqual(doc["commit"]["id"], self.git("rev-parse", "HEAD").strip())
            self.assertEqual(self.committed(), set(doc["paths"]) | set(doc["regenerated"]))
            self.assertIn("index.md", doc["regenerated"])
            self.assertEqual((doc["refusal"], doc["push"]["state"]), (None, "skipped"))
            self.assertIn("status: planned", self.read("projects/project-x.md"))
            self.assertEqual(self.git("log", "-1", "--format=%B").strip(), "projects: 1 file")
            fixture.assert_golden(self, "write.json", doc, normalise=_commit_placeholder)
        with self.subTest("another session's uncommitted edit survives and is never committed"):
            self.assertNotIn(DRAFT, self.committed())
            self.assertIn("unrelated draft", self.read(DRAFT))
            self.assertEqual(self.git("status", "--porcelain").strip(), f"M {DRAFT}")
        with self.subTest("without --json: the lines a person reads"):
            r = self.b("do", "set", "project-x", "next", "tidy up")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("projects/project-x.md: next = tidy up", r.stdout)
            self.assertRegex(r.stdout, r"committed [0-9a-f]{8}  projects: 1 file")
            self.assertNotIn(DRAFT, self.committed())
        with self.subTest("a refusal's document matches its golden"):
            self.append("projects/project-x.md", "changed\n")
            rc, dirty = self.do("set", "project-x", "next", "x")
            self.assertEqual(rc, 1)
            fixture.assert_golden(self, "write-refusal.json", dirty, normalise=_commit_placeholder)

    @budget(3, "one commit through the real gate and the hooks")
    def test_a_topic_starts_todays_meeting_and_regenerates_the_meetings_moc(self):
        page = f"resources/{SID}/{DAY}-{SID}.md"       # next was 2026-12-09, a day ago
        rc, doc = self.do("meet", "pat-doe", "--topic", "-1 on headcount")
        self.assertEqual((rc, doc["ok"], doc["paths"]), (0, True, [page]), doc["refusal"])
        self.assertIn("- [ ] -1 on headcount", self.read(page), "a topic may start with a dash")
        self.assertIn("status: planned", self.read(page))
        self.assertEqual(doc["ids"], {"topic": doc["notes"][0].split(" ", 1)[1]})
        self.assertIn("mocs/meetings.md", doc["regenerated"])
        self.assertEqual(self.committed(), {page, *doc["regenerated"]})


@budget(9, "a table of refusals on one store (about twenty in the first test, five in the second), each a CLI run and the snapshot's git calls (store left byte-identical, so one store serves every row), plus a clone and a plain store")
class Refusals(DoCase):
    """Every refusal code leaves HEAD, the index and every working file as they
    were, with another session's uncommitted edit planted throughout."""

    def assert_refused(self, code, argv, says=None, remedy=None, store=None, exit_code=1):
        before = self.snapshot(store)
        rc, doc = self.do(*argv, store=store)
        ref = doc["refusal"]
        self.assertEqual((rc, doc["ok"], ref and ref["code"]), (exit_code, False, code), ref)
        self.assertEqual((doc["commit"], doc["push"], doc["paths"]), (None, None, []))
        if says:
            self.assertIn(says, ref["message"])
        if remedy:
            self.assertIn(remedy, ref["remedy"] or "")
        self.assertEqual(self.snapshot(store), before, f"{argv}: a refusal changed the store")
        return ref

    def test_a_refusal_before_anything_is_written_leaves_the_store_byte_identical(self):
        self.plant_draft()
        base = self.snapshot()

        def appended(relp, text):
            def setup():
                undo = self.restoring(relp)
                self.append(relp, text)
                return undo
            return setup

        def placed(relp, text):
            def setup():
                undo = self.restoring(relp)
                self.put(relp, text)
                return undo
            return setup

        def deleted(relp):
            def setup():
                undo = self.restoring(relp)
                (self.store / relp).unlink()
                return undo
            return setup

        def staged():
            undo = self.restoring("projects/project-y.md")
            self.append("projects/project-y.md", "\nmid-commit\n")
            self.git("add", "projects/project-y.md")

            def unstage():
                self.git("reset", "-q")
                undo()
            return unstage

        def merging():
            head = self.store / ".git" / "MERGE_HEAD"
            head.write_text(self.git("rev-parse", "HEAD"), encoding="utf-8")
            return head.unlink

        nothing = None
        set_x = ("set", "project-x", "next", "x")
        # (behaviour, setup, argv, code, the message says, the remedy says)
        rows = (
            ("a page another session is editing", appended("projects/project-x.md", "\nother session\n"),
             set_x, "dirty", "projects/project-x.md", "brain commit projects/project-x.md"),
            ("a created path that is tracked but deleted in the working tree", deleted(HELD),
             ("meet", SID, "--date", "2026-12-02"), "dirty", HELD, None),
            ("an uncommitted page the plan reads, instead of carrying it in",
             appended(HELD, "- [ ] uncommitted topic from another session\n"),
             ("meet", SID, "--date", "2026-12-14"), "dirty", HELD, None),
            ("an uncommitted series page", appended(f"resources/{SID}.md", "\nmid-edit\n"),
             ("meet", SID, "--topic", "plan the offsite"), "dirty", f"resources/{SID}.md", None),
            ("a path that exists but is not a meeting",
             placed(f"resources/{SID}/2026-12-14-{SID}.md", "someone is writing this\n"),
             ("meet", SID, "--date", "2026-12-14"), "invalid", "not a meeting", None),
            ("another session's staged change", staged, set_x, "staged",
             "projects/project-y.md", "reset -q"),
            ("missing hooks", deleted(".git/hooks/pre-commit"), set_x, "hooks", None,
             "brain hooks --install"),
            ("a merge in progress", merging, set_x, "busy", "a merge", None),
            ("a page that does not exist", nothing, ("set", "no-such-page", "next", "x"),
             "not_found", "no page matching 'no-such-page'", None),
            ("an ambiguous ref", placed("areas/project-x.md", self.read("projects/project-y.md")),
             set_x, "ambiguous", "ambiguous", None),
            ("a bad value", nothing, ("set", "project-x", "status", "nonsense"), "invalid",
             "status must be", None),
            ("a verb do does not run", nothing, ("mv", "project-x", "archive/project-x"),
             "invalid", "not a verb", None),
            ("a meet form do does not run", nothing, ("meet", SID, "--prep"), "invalid",
             "starts a meeting", None),
            ("missing arguments", nothing, ("set", "project-x"), "invalid", None, None),
            ("a held meeting", nothing, ("meet", SID, "--date", "2026-12-02"), "done_page",
             "held", None),
            ("a raw file", placed("raw/2026-12-01-notes.md", self.read("projects/project-y.md")),
             ("set", "raw/2026-12-01-notes.md", "next", "x"), "immutable", "immutable", None),
        )
        for what, setup, argv, code, says, remedy in rows:
            with self.subTest(what):
                undo = setup() if setup else None
                try:
                    ref = self.assert_refused(code, argv, says, remedy)
                    if code == "busy":
                        self.assertNotIn("~/brain", ref["remedy"])
                finally:
                    if undo:
                        undo()
                self.assertEqual(self.snapshot(), base, f"{what}: the row's undo left a change")
        with self.subTest("a write with nothing to change commits nothing"):
            rc, doc = self.do("unset", "project-y", "next")
            self.assertEqual((rc, doc["ok"], doc["commit"], doc["paths"]), (0, True, None, []))
            self.assertIn("nothing to change", doc["notes"])
            self.assertEqual(self.snapshot(), base)
        with self.subTest("without --json a refusal is its message on stderr"):
            r = self.b("do", "set", "no-such-page", "next", "x")
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertIn("brain: no page matching 'no-such-page'", r.stderr)
            self.assertEqual(self.snapshot(), base)
        with self.subTest("a locked store"):
            clone = self.sb.root / "clone"
            self.sb.run(["git", "clone", "-q", self.store, clone], check=True)
            self.b("hooks", "--install", store=clone)
            self.assert_refused("locked", set_x, "store is locked", "brain encrypt --unlock",
                                store=clone)
        with self.subTest("a plain store"):
            plain = self.sb.mkstore("pl", plain=True)
            self.assert_refused("plain", set_x, "not encrypted", store=plain)
        self.assertIn("unrelated draft", self.read(DRAFT))

    def test_a_refusal_after_the_commit_began_puts_back_the_index_and_the_regenerated_files(self):
        """The gate or git refused the commit after the hook had regenerated and
        staged files: the rollback puts everything back."""
        self.plant_draft()
        base = self.snapshot()
        set_x = ("set", "project-x", "next", "x")
        with self.subTest("the gate"):
            page = f"resources/{SID}/2026-12-14-{SID}.md"
            self.assert_refused("gate", ("meet", SID, "--date", "2026-12-14", "--topic",
                                         "ABC-12 In Progress"), "brain check")
            self.assertFalse((self.store / page).exists())
        with self.subTest("a signing failure"):
            undo = self.gpg_program("#!/bin/sh\necho 'gpg: signing failed: no secret key' >&2\n"
                                    "exit 2\n")
            try:
                ref = self.assert_refused("sign", set_x, "no secret key")
                self.assertIsNotNone(ref["remedy"])
            finally:
                undo()
        with self.subTest("a failing commit-msg hook"):
            hook = ".git/hooks/commit-msg"
            undo = self.restoring(hook)
            lines = self.read(hook).split("\n")
            lines.insert(2, "echo 'simulated: the commit-msg hook said no' >&2; exit 1")
            self.put(hook, "\n".join(lines))
            try:
                self.assert_refused("commit", set_x, "simulated")
            finally:
                undo()
        with self.subTest("an internal error is exit 2 and the store is put back"):
            def boom(mod):
                def fail(paths):
                    raise RuntimeError("simulated")
                mod._commit_staged = fail
            r = self.b("do", "--json", *set_x, setup=boom)
            doc = json.loads(r.stdout)
            self.assertEqual((r.returncode, doc["ok"], doc["refusal"]["code"]), (2, False, "internal"))
            self.assertIn("RuntimeError: simulated", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), base, "a refusal after the commit began changed the store")
        with self.subTest("a generated file another session changed meanwhile is left as it is"):
            # the shim stands in for a PIN prompt: another session edits a generated file, then it fails
            moc = self.store / "mocs" / "people.md"
            undo = self.gpg_program(f"#!/bin/sh\necho 'edited by another session' >> '{moc}'\n"
                                    "echo 'gpg: signing failed: Operation cancelled' >&2\nexit 2\n")
            try:
                rc, doc = self.do(*set_x)
                self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
                self.assertIn("edited by another session", moc.read_text(encoding="utf-8"))
                self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
                self.assertNotIn("next: x", self.read("projects/project-x.md"))
                self.assertEqual(self.git("rev-parse", "HEAD"), base[0])
            finally:
                undo()
        self.assertIn("unrelated draft", self.read(DRAFT))


@budget(4, "a commit and a push to a real bare remote, through the pre-push gate")
class Pushes(DoCase):
    def test_an_unreachable_remote_fails_the_push_and_the_commit_stands(self):
        self.git("remote", "add", "origin", str(self.sb.root / "nowhere.git"))
        rc, doc = self.do("set", "project-x", "next", "x")
        self.assertEqual((rc, doc["ok"], doc["push"]["state"]), (0, True, "failed"))
        self.assertTrue(doc["push"]["detail"])
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), doc["commit"]["id"])

    @budget(6, "two commits, each pushed to a real bare remote through the pre-push gate")
    def test_the_push_is_reported_and_the_commit_id_is_the_rebased_one_when_the_remote_moved(self):
        remote = self.sb.empty_repo(self.sb.root / "remote.git", bare=True)
        self.git("remote", "add", "origin", str(remote))
        # the remote's starting point, by a push that finds nothing to rebase onto
        rc, doc = self.do("set", "project-x", "next", "first")
        self.assertEqual((rc, doc["push"]), (0, {"state": "ok", "detail": None}), "the first push")
        self.assertEqual(self.sb.git(remote, "rev-parse", "main").stdout.strip(),
                         doc["commit"]["id"], "the first push reached the remote")
        self.assertFalse(any("rebased" in n for n in doc["notes"]), doc["notes"])
        other = self.sb.root / "other"
        self.sb.git(self.sb.root, "clone", "-q", str(remote), str(other), extra=self.env)
        # a clone has no identity, and git cannot make one up on a host with no domain name
        self.sb.git(other, "config", "user.email", "t@example.invalid")
        self.sb.git(other, "config", "user.name", "t")
        self.put("goals/moved-on.md", "x\n", store=other)
        self.sb.git(other, "add", "-A", extra=self.env)
        self.sb.git(other, "commit", "-q", "--no-verify", "-m", "goals: 1 file", extra=self.env)
        self.sb.git(other, "push", "-q", "origin", "main", extra=self.env)
        rc, doc = self.do("set", "project-x", "next", "x")
        self.assertEqual((rc, doc["push"]), (0, {"state": "ok", "detail": None}))
        head = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(doc["commit"]["id"], head)
        self.assertEqual(self.sb.git(remote, "rev-parse", "main").stdout.strip(), head,
                         "the push reached the remote")
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), doc["commit"]["message"])
        self.assertTrue(any("rebased" in n for n in doc["notes"]), doc["notes"])


if __name__ == "__main__":
    unittest.main()
