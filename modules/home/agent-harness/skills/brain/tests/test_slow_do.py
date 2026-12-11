"""Slow tier: `brain do` on a real, encrypted store (design v21 §3.3, lean): the
write set is committed alone with a generated message, another session's
uncommitted work is never written over or committed, and every refusal leaves
the store exactly as it was (HEAD, the index tree, every working file)."""

from __future__ import annotations

import hashlib
import json
import os
import unittest

import schemacheck
from fixture import HERE, SKILL, SandboxCase, budget, git_dates, require_tools, tclock, tree_bytes
from workload import SEED_SERIES

DAY = "2026-12-10"
GOLDEN = HERE / "golden"
SID = SEED_SERIES


def schema():
    return json.loads((SKILL / "schemas" / "brain.write.v1.json").read_text(encoding="utf-8"))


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
        """(exit code, document) of `brain do --json ARGV`."""
        r = self.b("do", "--json", *argv, **kw)
        doc = json.loads(r.stdout)
        self.assertEqual(schemacheck.check(doc, schema()), [], argv)
        return r.returncode, doc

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

    def snapshot(self, store=None):
        """Everything a refusal must leave alone: HEAD, the index's tree, every
        working file, the status."""
        store = store or self.store
        working = hashlib.sha1(repr(sorted(tree_bytes(store).items())).encode()).hexdigest()
        return (self.git("rev-parse", "HEAD", store=store), self.git("write-tree", store=store),
                working, self.git("status", "--porcelain", store=store))

    def refused(self, code, *argv, says=None, store=None, exit_code=1):
        """`do ARGV` is refused with `code` and changes nothing."""
        before = self.snapshot(store)
        rc, doc = self.do(*argv, store=store)
        self.assertEqual((rc, doc["ok"], doc["refusal"]["code"]), (exit_code, False, code),
                         doc["refusal"])
        self.assertEqual((doc["commit"], doc["push"], doc["paths"]), (None, None, []))
        if says:
            self.assertIn(says, doc["refusal"]["message"])
        self.assertEqual(self.snapshot(store), before, f"{argv}: a refusal changed the store")
        return doc["refusal"]

    def committed(self):
        """The paths of the last commit."""
        return set(self.git("show", "--name-only", "--format=", "HEAD").split())


@budget(3, "each test commits through the real gate and the hooks (about 1 s a commit over git-crypt: the CLI, its clean filter on add, the pre-commit reindex and check with their decrypting reads, the commit-msg and post-commit hooks)")
class Successes(DoCase):
    def test_a_set_commits_exactly_its_path_plus_the_regenerated_files(self):
        rc, doc = self.do("set", "project-x", "status", "planned")
        self.assertEqual((rc, doc["ok"], doc["verb"]), (0, True, "set"))
        self.assertEqual(doc["argv"], ["set", "project-x", "status", "planned"])
        self.assertEqual(doc["paths"], ["projects/project-x.md"])
        self.assertEqual(doc["commit"]["message"], "projects: 1 file")
        self.assertEqual(doc["commit"]["id"], self.git("rev-parse", "HEAD").strip())
        self.assertEqual(self.committed(), set(doc["paths"]) | set(doc["regenerated"]))
        self.assertIn("index.md", doc["regenerated"])
        self.assertEqual((doc["refusal"], doc["push"]["state"]), (None, "skipped"))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIn("status: planned", self.read("projects/project-x.md"))
        self.assertEqual(self.git("log", "-1", "--format=%B").strip(), "projects: 1 file")

    def test_moving_a_date_is_a_set_on_the_date_field(self):
        rc, doc = self.do("set", "project-x", "due", "2027-01-05")
        self.assertEqual((rc, doc["paths"]), (0, ["projects/project-x.md"]))
        self.assertIn("due: 2027-01-05", self.read("projects/project-x.md"))

    def test_unset_removes_the_field(self):
        rc, doc = self.do("unset", "project-x", "next")
        self.assertEqual((rc, doc["ok"]), (0, True))
        self.assertNotIn("next:", self.read("projects/project-x.md"))

    def test_a_value_that_starts_with_a_dash_is_a_value(self):
        rc, doc = self.do("set", "project-x", "next", "-1 on the list: check the notes")
        self.assertEqual((rc, doc["ok"]), (0, True))
        self.assertIn("-1 on the list", self.read("projects/project-x.md"))

    def test_done_stamps_the_page(self):
        rc, doc = self.do("done", "project-y")
        self.assertEqual((rc, doc["paths"]), (0, ["projects/project-y.md"]))
        text = self.read("projects/project-y.md")
        self.assertIn("status: done", text)
        self.assertIn(f"finished: {DAY}", text)

    def test_tick_a_milestone_by_its_id(self):
        page = json.loads(self.b("page", "project-x", "--json").stdout)
        ms = next(i for i in page["milestones"]["items"] if i["id"] and not i["done"])
        rc, doc = self.do("tick", ms["id"])
        self.assertEqual((rc, doc["paths"]), (0, ["projects/project-x.md"]))
        self.assertIn(f"- [x] {ms['date']} — {ms['text']}", self.read("projects/project-x.md"))
        rc, again = self.do("tick", ms["id"])
        self.assertEqual((rc, again["ok"], again["commit"], again["notes"]),
                         (0, True, None, ["nothing to change"]))

    def test_tick_a_topic_by_its_id(self):
        meeting = f"resources/{SID}/2026-12-02-{SID}.md"
        topics = json.loads(self.b("page", meeting, "--json").stdout)["topics"]
        topic = next(t for t in topics if t["state"] == "open")
        rc, doc = self.do("tick", topic["id"])
        self.assertEqual((rc, doc["paths"]), (0, [meeting]))
        self.assertIn(f"- [x] {topic['text']}", self.read(meeting))

    def test_meet_start_creates_the_planned_page_and_regenerates_the_meetings_moc(self):
        rc, doc = self.do("meet", SID, "--date", "2026-12-14")
        page = f"resources/{SID}/2026-12-14-{SID}.md"
        self.assertEqual((rc, doc["paths"]), (0, [page]))
        self.assertIn("mocs/meetings.md", doc["regenerated"])
        self.assertEqual(self.committed(), {page, *doc["regenerated"]})

    @budget(4, "a start with a topic, then a second topic: two commits")
    def test_meet_topic_adds_a_topic_to_the_next_meeting(self):
        rc, doc = self.do("meet", "pat-doe", "--date", "2026-12-14", "--topic", "ask about the plan")
        page = f"resources/{SID}/2026-12-14-{SID}.md"
        self.assertEqual((rc, doc["paths"]), (0, [page]))
        topic = next(n for n in doc["notes"] if n.startswith("topic "))[len("topic "):]
        self.assertIn("- [ ] ask about the plan", self.read(page))
        rc, again = self.do("meet", "pat-doe", "--topic", "send the notes")
        self.assertEqual((rc, again["paths"]), (0, [page]))     # the planned page, now the next
        self.assertEqual(topic, f"{page}#2026-12-14#{hashlib.sha1(b'ask about the plan').hexdigest()[:6]}")

    def test_meet_topic_on_a_series_that_missed_its_date_starts_todays_page(self):
        page = f"resources/{SID}/{DAY}-{SID}.md"       # next was 2026-12-09, a day ago
        rc, doc = self.do("meet", "pat-doe", "--topic", "plan the offsite")
        self.assertEqual((rc, doc["ok"], doc["paths"]), (0, True, [page]))
        self.assertIn("- [ ] plan the offsite", self.read(page))
        self.assertIn("status: planned", self.read(page))

    @budget(4, "a commit and a dirty refusal")
    def test_the_documents_match_their_goldens(self):
        rc, ok = self.do("set", "project-x", "status", "planned")
        self.assertEqual(rc, 0)
        self.golden("write.json", ok)
        self.append("projects/project-x.md", "changed\n")
        rc, dirty = self.do("set", "project-x", "next", "x")
        self.assertEqual(rc, 1)
        self.golden("write-refusal.json", dirty)

    def golden(self, name, doc):
        norm = json.loads(json.dumps(doc))
        if norm["commit"]:
            norm["commit"]["id"] = "<commit>"
        path = GOLDEN / name
        if os.environ.get("BRAIN_UPDATE_GOLDEN") == "1":
            path.write_text(json.dumps(norm, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), norm, name)


@budget(3, "each test commits through the real gate and the hooks (about 1 s a commit over git-crypt)")
class OtherSessions(DoCase):
    def test_a_dirty_path_refuses_and_the_other_edit_is_kept(self):
        self.append("projects/project-x.md", "\nother session\n")
        ref = self.refused("dirty", "set", "project-x", "next", "x", says="projects/project-x.md")
        self.assertEqual(ref["remedy"], "brain commit projects/project-x.md")
        self.assertIn("other session", self.read("projects/project-x.md"))

    def test_an_unrelated_uncommitted_edit_survives_a_success_and_is_never_committed(self):
        self.append("goals/example-goal.md", "\nunrelated draft\n")
        rc, doc = self.do("set", "project-x", "next", "walk the scripts")
        self.assertEqual(rc, 0, doc)
        self.assertNotIn("goals/example-goal.md", self.committed())
        self.assertIn("unrelated draft", self.read("goals/example-goal.md"))
        self.assertIn("goals/example-goal.md", self.git("status", "--porcelain"))

    def test_an_unrelated_uncommitted_edit_survives_a_refusal(self):
        self.append("goals/example-goal.md", "\nunrelated draft\n")
        self.refused("invalid", "set", "project-x", "status", "nonsense")
        self.assertIn("unrelated draft", self.read("goals/example-goal.md"))

    def test_a_created_path_that_is_tracked_but_deleted_in_the_working_tree_is_dirty(self):
        held = f"resources/{SID}/2026-12-02-{SID}.md"
        (self.store / held).unlink()          # someone is mid-way through removing it
        self.refused("dirty", "meet", SID, "--date", "2026-12-02", says=held)

    def test_a_path_that_exists_but_is_not_a_meeting_is_invalid(self):
        self.put(f"resources/{SID}/2026-12-14-{SID}.md", "someone is writing this\n")
        self.refused("invalid", "meet", SID, "--date", "2026-12-14", says="not a meeting")

    def test_an_uncommitted_page_the_plan_reads_refuses_instead_of_being_carried_in(self):
        held = f"resources/{SID}/2026-12-02-{SID}.md"
        self.append(held, "- [ ] uncommitted topic from another session\n")
        self.refused("dirty", "meet", SID, "--date", "2026-12-14", says=held)
        self.assertIn("uncommitted topic", self.read(held))

    def test_an_uncommitted_series_page_refuses_a_meeting(self):
        self.append(f"resources/{SID}.md", "\nmid-edit\n")
        self.refused("dirty", "meet", SID, "--topic", "plan the offsite", says=f"resources/{SID}.md")

    def test_a_topic_that_starts_with_a_dash_is_a_topic(self):
        rc, doc = self.do("meet", SID, "--topic", "-1 on headcount")
        self.assertEqual((rc, doc["ok"]), (0, True), doc["refusal"])
        self.assertEqual(doc["ids"], {"topic": doc["notes"][0].split(" ", 1)[1]})

    def test_a_staged_change_of_another_session_refuses(self):
        self.append("projects/project-y.md", "\nmid-commit\n")
        self.git("add", "projects/project-y.md")
        ref = self.refused("staged", "set", "project-x", "next", "x", says="projects/project-y.md")
        self.assertIn("M  projects/project-y.md", self.git("status", "--porcelain"))
        self.assertIn("reset -q", ref["remedy"])      # what resolves it when nothing is committing


@budget(4, "a refusal after the commit began: the gate or git refused it, and the hook had already regenerated and staged files that must be put back")
class Refusals(DoCase):
    def test_gate_refusal_puts_back_the_index_and_the_regenerated_files(self):
        page = f"resources/{SID}/2026-12-14-{SID}.md"
        ref = self.refused("gate", "meet", SID, "--date", "2026-12-14", "--topic",
                           "ABC-12 In Progress")
        self.assertIn("brain check", ref["message"])
        self.assertFalse((self.store / page).exists())
        self.assertFalse((self.store / "resources" / SID / "2026-12-14").exists())

    def test_a_signing_failure_is_sign(self):
        shim = self.sb.root / "gpg-fail"
        shim.write_text("#!/bin/sh\necho 'gpg: signing failed: no secret key' >&2\nexit 2\n",
                        encoding="utf-8")
        shim.chmod(0o755)
        self.git("config", "gpg.program", str(shim))
        self.git("config", "commit.gpgsign", "true")
        ref = self.refused("sign", "set", "project-x", "next", "x")
        self.assertIn("no secret key", ref["message"])
        self.assertIsNotNone(ref["remedy"])

    def test_a_refusal_leaves_a_generated_file_another_session_changed_meanwhile(self):
        # the shim stands in for a PIN prompt: another session edits a generated file, then it fails
        moc = self.store / "mocs" / "people.md"
        shim = self.sb.root / "gpg-slow-fail"
        shim.write_text(f"#!/bin/sh\necho 'edited by another session' >> '{moc}'\n"
                        "echo 'gpg: signing failed: Operation cancelled' >&2\nexit 2\n",
                        encoding="utf-8")
        shim.chmod(0o755)
        self.git("config", "gpg.program", str(shim))
        self.git("config", "commit.gpgsign", "true")
        rc, doc = self.do("set", "project-x", "next", "x")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        self.assertIn("edited by another session", moc.read_text(encoding="utf-8"))
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertNotIn("next: x", self.read("projects/project-x.md"))

    def test_a_failing_commit_msg_hook_is_commit(self):
        hook = self.store / ".git" / "hooks" / "commit-msg"
        lines = hook.read_text(encoding="utf-8").split("\n")
        lines.insert(2, "echo 'simulated: the commit-msg hook said no' >&2; exit 1")
        hook.write_text("\n".join(lines), encoding="utf-8")
        ref = self.refused("commit", "set", "project-x", "next", "x")
        self.assertIn("simulated", ref["message"])

    def test_an_internal_error_is_exit_two_and_the_store_is_put_back(self):
        before = self.snapshot()

        def boom(mod):
            def fail(paths):
                raise RuntimeError("simulated")
            mod._commit_staged = fail
        r = self.b("do", "--json", "set", "project-x", "next", "x", setup=boom)
        doc = json.loads(r.stdout)
        self.assertEqual((r.returncode, doc["ok"], doc["refusal"]["code"]), (2, False, "internal"))
        self.assertIn("RuntimeError: simulated", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)


@budget(3, "each test runs one `do` against a store in a particular state")
class Preconditions(DoCase):
    def test_a_locked_store_is_locked(self):
        clone = self.sb.root / "clone"
        self.sb.run(["git", "clone", "-q", self.store, clone], check=True)
        self.b("hooks", "--install", store=clone)
        ref = self.refused("locked", "set", "project-x", "next", "x", store=clone,
                           says="store is locked")
        self.assertIn("brain encrypt --unlock", ref["remedy"])

    def test_a_plain_store_is_plain(self):
        plain = self.sb.mkstore("pl", plain=True)
        self.refused("plain", "set", "project-x", "next", "x", store=plain, says="not encrypted")

    def test_missing_hooks_are_hooks(self):
        (self.store / ".git" / "hooks" / "pre-commit").unlink()
        ref = self.refused("hooks", "set", "project-x", "next", "x")
        self.assertEqual(ref["remedy"], "brain hooks --install")

    def test_an_operation_in_progress_is_busy(self):
        (self.store / ".git" / "MERGE_HEAD").write_text(self.git("rev-parse", "HEAD"),
                                                        encoding="utf-8")
        ref = self.refused("busy", "set", "project-x", "next", "x", says="a merge")
        self.assertNotIn("~/brain", ref["remedy"])

    def test_a_page_that_does_not_exist_is_not_found(self):
        self.refused("not_found", "set", "no-such-page", "next", "x")

    def test_an_ambiguous_ref_is_ambiguous(self):
        self.put("areas/project-x.md", self.read("projects/project-y.md"))
        self.refused("ambiguous", "set", "project-x", "next", "x", says="ambiguous")

    def test_a_bad_value_is_invalid(self):
        self.refused("invalid", "set", "project-x", "status", "nonsense", says="status must be")

    def test_a_verb_do_does_not_run_is_invalid(self):
        self.refused("invalid", "mv", "project-x", "archive/project-x", says="not a verb")
        self.refused("invalid", "meet", SID, "--prep", says="starts a meeting")
        self.refused("invalid", "set", "project-x")

    def test_a_held_meeting_is_done_page(self):
        self.refused("done_page", "meet", SID, "--date", "2026-12-02", says="held")

    def test_a_raw_file_is_immutable(self):
        raw = "raw/2026-12-01-notes.md"
        self.put(raw, self.read("projects/project-y.md"))
        self.refused("immutable", "set", raw, "next", "x", says="immutable")

    def test_the_default_store_is_refused_under_a_test_clock(self):
        r = self.sb.brain("do", "--json", "set", "x", "next", "y", extra=self.env,
                          unset=("BRAIN_DIR",))
        self.assertEqual(r.returncode, 1)
        self.assertIn("refusing `do` on the default store", r.stderr)


@budget(4, "a commit and a push to a real bare remote, through the pre-push gate")
class Pushes(DoCase):
    def test_push_ok_with_a_bare_remote(self):
        remote = self.sb.empty_repo(self.sb.root / "remote.git", bare=True)
        self.git("remote", "add", "origin", str(remote))
        rc, doc = self.do("set", "project-x", "next", "x")
        self.assertEqual((rc, doc["push"]), (0, {"state": "ok", "detail": None}))
        self.assertEqual(self.sb.git(remote, "rev-parse", "main").stdout.strip(),
                         doc["commit"]["id"])

    def test_an_unreachable_remote_fails_the_push_and_the_commit_stands(self):
        self.git("remote", "add", "origin", str(self.sb.root / "nowhere.git"))
        rc, doc = self.do("set", "project-x", "next", "x")
        self.assertEqual((rc, doc["ok"], doc["push"]["state"]), (0, True, "failed"))
        self.assertTrue(doc["push"]["detail"])
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), doc["commit"]["id"])


    def test_the_commit_id_is_the_rebased_one_when_the_push_found_the_remote_moved(self):
        remote = self.sb.empty_repo(self.sb.root / "remote.git", bare=True)
        self.git("remote", "add", "origin", str(remote))
        # the remote's starting point: no P1 run (it has its own tests)
        self.git("push", "-q", "--no-verify", "origin", "main")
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
        self.assertEqual((rc, doc["push"]["state"]), (0, "ok"))
        head = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(doc["commit"]["id"], head)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), doc["commit"]["message"])
        self.assertTrue(any("rebased" in n for n in doc["notes"]), doc["notes"])


@budget(3, "one commit through the real gate and the hooks")
class TextForm(DoCase):
    def test_without_json_the_lines_a_person_reads(self):
        r = self.b("do", "set", "project-x", "next", "tidy up")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("projects/project-x.md: next = tidy up", r.stdout)
        self.assertRegex(r.stdout, r"committed [0-9a-f]{8}  projects: 1 file")

    def test_a_refusal_prints_its_message_on_stderr(self):
        r = self.b("do", "set", "no-such-page", "next", "x")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("brain: no page matching 'no-such-page'", r.stderr)


if __name__ == "__main__":
    unittest.main()
