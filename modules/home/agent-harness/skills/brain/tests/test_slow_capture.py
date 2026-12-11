"""Slow tier: `capture --commit` and `--drop` on a real, encrypted store (design
v21 §4.4): each commits only its own line, another session's uncommitted lines
stay in the working inbox and out of every commit, the staged blob is ciphertext,
and a refusal changes nothing."""

from __future__ import annotations

import hashlib
import json
import unittest

import schemacheck
from fixture import SKILL, SandboxCase, budget, git_dates, require_tools, tclock, tree_bytes

DAY = "2026-12-10"
INBOX = "raw/inbox.md"
HEADER = b"\x00GITCRYPT\x00"


def schema():
    return json.loads((SKILL / "schemas" / "brain.write.v1.json").read_text(encoding="utf-8"))


@budget(3, "each test commits through the real gate and the hooks (about 1 s a commit over git-crypt: the CLI, its clean filter on add, the pre-commit reindex and check with their decrypting reads, the commit-msg and post-commit hooks)")
class CaptureCase(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp3c", variant="full")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, **kw):
        return self.sb.brain(*args, extra=self.env, **kw)

    def write(self, *argv):
        """(exit code, brain.write/1 document) of `brain capture ARGV --json`."""
        r = self.b("capture", *argv, "--json")
        doc = json.loads(r.stdout)
        self.assertEqual(schemacheck.check(doc, schema()), [], argv)
        return r.returncode, doc

    def git(self, *args, check=True):
        return self.sb.git(self.store, *args, extra=self.env, check=check).stdout

    def working(self):
        return (self.store / INBOX).read_text(encoding="utf-8")

    def head(self):
        """HEAD's inbox, decrypted (a plain `git show` prints ciphertext)."""
        return self.git("cat-file", "--filters", f"HEAD:{INBOX}")

    def add_uncommitted(self, line):
        (self.store / INBOX).write_text(self.working() + line + "\n", encoding="utf-8")

    def snapshot(self):
        return (self.git("rev-parse", "HEAD"), self.git("write-tree"),
                hashlib.sha1(repr(sorted(tree_bytes(self.store).items())).encode()).hexdigest())

    def entry_id(self, text):
        entries = json.loads(self.b("inbox", "--json").stdout)["entries"]
        return next(e["id"] for e in entries if e["text"].endswith(text))


class UnreadableHead(CaptureCase):
    def test_a_head_inbox_that_cannot_be_read_is_never_replaced_by_a_new_one(self):
        # HEAD's inbox holds a stray byte (committed past the gate); the working copy was repaired
        (self.store / INBOX).write_bytes(b"# Inbox\n\n- 2026-12-09 08:00 \xff old\n")
        self.git("add", INBOX)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "raw: 1 file")
        (self.store / INBOX).write_text("# Inbox\n\n- 2026-12-09 08:00 old\n", encoding="utf-8")
        before = self.snapshot()
        r = self.b("capture", "mine", "--commit", "--json")
        doc = json.loads(r.stdout)
        self.assertEqual((r.returncode, doc["ok"], doc["refusal"]["code"]), (2, False, "internal"))
        self.assertIn("not UTF-8", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)


class Commit(CaptureCase):
    def test_another_sessions_line_stays_uncommitted_and_mine_is_committed_alone(self):
        self.add_uncommitted("- 2026-12-10 08:00 — other session")
        rc, doc = self.write("mine", "--about", "project-x", "--commit")
        self.assertEqual((rc, doc["ok"], doc["paths"], doc["verb"]), (0, True, [INBOX], "capture"))
        self.assertEqual(doc["commit"]["message"], "raw: 1 file")
        self.assertTrue(doc["notes"][0].startswith("entry e-"))
        self.assertNotIn("other session", self.head())
        self.assertIn("re: [[project-x]] — mine", self.head())
        self.assertIn("other session", self.working())
        self.assertIn("re: [[project-x]] — mine", self.working())
        self.assertIn(f"M {INBOX}", self.git("status", "--porcelain"))      # their line, still dirty
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "raw: 1 file")

    def test_the_entry_id_is_data_in_ids_and_the_one_the_inbox_reads(self):
        rc, doc = self.write("mine", "--commit")
        self.assertEqual(doc["ids"], {"entry": self.entry_id("mine")})
        self.assertEqual(doc["notes"], [f"entry {self.entry_id('mine')}"])
        rc, dropped = self.write("--drop", doc["ids"]["entry"])
        self.assertEqual(dropped["ids"], doc["ids"])

    def test_the_text_given_twice_is_refused_as_the_legacy_path_does(self):
        before = self.snapshot()
        rc, doc = self.write("positional", "--text", "option", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "invalid"))
        self.assertIn("give the text once", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_the_staged_blob_is_ciphertext(self):
        self.write("mine", "--commit")
        blob = self.sb.run(["git", "-C", self.store, "cat-file", "blob", f"HEAD:{INBOX}"],
                           text=False, check=True).stdout
        self.assertTrue(blob.startswith(HEADER))

    def test_an_unknown_about_ref_is_not_found_and_changes_nothing(self):
        before = self.snapshot()
        rc, doc = self.write("mine", "--about", "no-such-page", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "not_found"))
        self.assertEqual(self.snapshot(), before)

    def test_a_raw_capture_from_an_argument_is_committed_and_immutable(self):
        rc, doc = self.write("--title", "call-notes", "--text", "line one\nline two", "--commit")
        path = f"raw/{DAY}-call-notes.md"
        self.assertEqual((rc, doc["paths"]), (0, [path]))
        self.assertEqual(self.git("cat-file", "--filters", f"HEAD:{path}"), "line one\nline two\n")
        before = self.snapshot()
        rc, again = self.write("--title", "call-notes", "--text", "other", "--commit")
        self.assertEqual((rc, again["refusal"]["code"]), (1, "immutable"))
        self.assertEqual(self.snapshot(), before)

    def test_an_empty_raw_file_name_is_refused_and_changes_nothing(self):
        before = self.snapshot()
        rc, doc = self.write("--title", "", "--text", "line one\nline two", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "invalid"))
        self.assertIn("--title needs a file name", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_a_failed_signing_leaves_the_inbox_as_before(self):
        shim = self.sb.root / "gpg-fail"
        shim.write_text("#!/bin/sh\necho 'gpg: signing failed: no secret key' >&2\nexit 2\n",
                        encoding="utf-8")
        shim.chmod(0o755)
        self.git("config", "gpg.program", str(shim))
        self.git("config", "commit.gpgsign", "true")
        self.add_uncommitted("- 2026-12-10 08:00 — other session")
        before = self.snapshot()
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        self.assertEqual(self.snapshot(), before)

    def slow_signing_shim(self, line):
        """gpg.program standing in for a PIN prompt that times out while another
        session captures: it appends `line` to the working inbox, then fails."""
        shim = self.sb.root / "gpg-slow-fail"
        shim.write_text(f"#!/bin/sh\nprintf '%s\\n' '{line}' >> '{self.store / INBOX}'\n"
                        "echo 'gpg: signing failed: Operation cancelled' >&2\nexit 2\n",
                        encoding="utf-8")
        shim.chmod(0o755)
        self.git("config", "gpg.program", str(shim))
        self.git("config", "commit.gpgsign", "true")

    def test_a_refused_capture_keeps_what_another_session_captured_meanwhile(self):
        other = "- 2026-12-10 10:00 — captured by another session during signing"
        self.slow_signing_shim(other)
        head, tree = self.git("rev-parse", "HEAD"), self.git("write-tree")
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        self.assertIn(other, self.working().split("\n"))
        self.assertNotIn("— mine", self.working())
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("write-tree")), (head, tree))
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_a_refused_drop_puts_the_line_back_where_it_was_and_keeps_the_other_capture(self):
        self.write("first", "--commit")
        self.write("second", "--commit")
        eid = self.entry_id("first")
        other = "- 2026-12-10 10:00 — captured by another session during signing"
        self.slow_signing_shim(other)
        rc, doc = self.write("--drop", eid)
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        lines = [ln for ln in self.working().split("\n") if ln.startswith("- ")]
        self.assertEqual([ln.split(" — ", 1)[1] for ln in lines][-3:],
                         ["first", "second", other.split(" — ", 1)[1]])
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_a_refused_first_capture_keeps_the_line_another_session_wrote_to_the_new_inbox(self):
        self.git("rm", "-q", "-f", INBOX)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "raw: 1 file")
        self.slow_signing_shim("- 2026-12-10 10:00 — other")
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        # the other session's line stays, ours is gone
        self.assertEqual([ln for ln in self.working().split("\n") if ln.startswith("- ")],
                         ["- 2026-12-10 10:00 — other"])

    def test_a_staged_change_of_another_session_refuses_and_changes_nothing(self):
        self.git("rm", "-q", "--cached", "projects/project-y.md")
        before = self.snapshot()
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "staged"))
        self.assertEqual(self.snapshot(), before)

    def test_a_raw_capture_meets_the_same_preconditions_as_an_inbox_line(self):
        # a foreign staged page: refused, nothing changed, the foreign file still staged
        self.git("rm", "-q", "--cached", "projects/project-y.md")
        before = self.snapshot()
        rc, doc = self.write("--title", "note1", "--text", "a pasted note", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "staged"))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.git("diff", "--cached", "--name-only").split(), ["projects/project-y.md"])
        self.assertFalse(list((self.store / "raw").glob("*note1*")))
        self.git("reset", "-q")
        # missing hooks
        (self.store / ".git" / "hooks" / "pre-commit").unlink()
        rc, doc = self.write("--title", "note1", "--text", "a pasted note", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "hooks"))
        self.assertEqual(doc["refusal"]["remedy"], "brain hooks --install")
        self.assertFalse(list((self.store / "raw").glob("*note1*")))

    def test_a_raw_capture_in_a_locked_store_is_locked_with_the_unlock_remedy(self):
        clone = self.sb.root / "clone"
        self.sb.run(["git", "clone", "-q", self.store, clone], check=True)
        self.sb.brain("hooks", "--install", extra={**self.env, "BRAIN_DIR": str(clone)})
        r = self.sb.brain("capture", "--title", "note1", "--text", "a pasted note", "--commit",
                          "--json", extra={**self.env, "BRAIN_DIR": str(clone)})
        doc = json.loads(r.stdout)
        self.assertEqual((r.returncode, doc["refusal"]["code"]), (1, "locked"))
        self.assertIn("brain encrypt --unlock", doc["refusal"]["remedy"])
        self.assertFalse(list((clone / "raw").glob("*note1*")))

    def test_a_plain_store_refuses_with_a_document(self):
        plain = self.sb.mkstore("pl", plain=True)
        r = self.sb.brain("capture", "mine", "--commit", "--json",
                          extra={**self.env, "BRAIN_DIR": str(plain)})
        doc = json.loads(r.stdout)
        self.assertEqual((r.returncode, doc["refusal"]["code"]), (1, "plain"))

    def test_without_json_a_commit_prints_the_lines_a_person_reads(self):
        r = self.b("capture", "mine", "--commit")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("raw/inbox.md ← entry e-", r.stdout)
        self.assertRegex(r.stdout, r"committed [0-9a-f]{8}  raw: 1 file")


class Drop(CaptureCase):
    def test_a_drop_removes_exactly_that_line_and_keeps_another_sessions(self):
        self.add_uncommitted("- 2026-12-10 08:00 — other session")
        self.write("mine", "--commit")
        eid = self.entry_id("mine")
        rc, doc = self.write("--drop", eid)
        self.assertEqual((rc, doc["ok"], doc["paths"]), (0, True, [INBOX]))
        self.assertEqual(doc["commit"]["message"], "raw: 1 file")
        self.assertNotIn("mine", self.head())
        self.assertNotIn("mine", self.working())
        self.assertIn("other session", self.working())
        self.assertNotIn("other session", self.head())

    def test_a_second_drop_of_the_same_entry_is_not_found(self):
        self.write("mine", "--commit")
        eid = self.entry_id("mine")
        self.write("--drop", eid)
        before = self.snapshot()
        rc, doc = self.write("--drop", eid)
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "not_found"))
        self.assertIn("already filed or removed", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_an_entry_that_is_not_committed_cannot_be_dropped(self):
        self.add_uncommitted("- 2026-12-10 08:00 — only in the working file")
        eid = self.entry_id("only in the working file")
        before = self.snapshot()
        rc, doc = self.write("--drop", eid)
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "not_found"))
        self.assertEqual(self.snapshot(), before)

    def test_an_entry_a_session_is_filing_is_not_dropped(self):
        self.write("mine", "--commit")
        eid = self.entry_id("mine")
        lines = [ln for ln in self.working().split("\n") if not ln.endswith("— mine")]
        (self.store / INBOX).write_text("\n".join(lines), encoding="utf-8")   # filed, uncommitted
        before = self.snapshot()
        rc, doc = self.write("--drop", eid)
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "not_found"))
        self.assertIn("a session is filing this entry", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_of_two_identical_lines_the_newest_goes(self):
        same = "- 2026-12-10 09:00 — same words"
        text = f"# Inbox\n\nUnprocessed captures.\n\n{same}\n- 2026-12-10 09:05 — between\n{same}\n"
        (self.store / INBOX).write_text(text, encoding="utf-8")
        self.git("add", INBOX)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "raw: 1 file")
        eid = self.entry_id("same words")
        rc, doc = self.write("--drop", eid)
        self.assertEqual(rc, 0, doc)
        self.assertEqual(self.working(),
                         f"# Inbox\n\nUnprocessed captures.\n\n{same}\n"
                         "- 2026-12-10 09:05 — between\n")
        self.assertEqual(self.head(), self.working())

    def test_a_malformed_id_is_invalid(self):
        rc, doc = self.write("--drop", "not-an-id")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "invalid"))


if __name__ == "__main__":
    unittest.main()
