"""Slow tier: `capture --commit` and `--drop` on a real, encrypted store (design v22):
each commits only its own file, another session's uncommitted capture files stay in the
working tree and out of every commit, the staged blob is ciphertext, a refusal changes
nothing, and filing (a `git rm` of the file) goes through `brain commit` while an
in-place edit is refused by the gate."""

from __future__ import annotations

import hashlib
import json
import unittest

import schemacheck
from fixture import SKILL, SandboxCase, budget, git_dates, require_tools, tclock, tree_bytes

DAY = "2026-12-10"
INBOX = "raw/inbox"
HEADER = b"\x00GITCRYPT\x00"
OTHER = "---\ncaptured: 2026-12-10 08:00\n---\nother session\n"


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

    def inbox(self):
        """The entries `brain inbox --json` lists, oldest first."""
        return json.loads(self.b("inbox", "--json").stdout)["entries"]

    def entry(self, text):
        return next(e for e in self.inbox() if e["text"] == text)

    def head_files(self):
        return [x for x in self.git("ls-tree", "-r", "--name-only", "HEAD", "--", INBOX + "/")
                .split("\n") if x]

    def head_text(self, path):
        """A committed file, decrypted (a plain `git show` prints ciphertext)."""
        return self.git("cat-file", "--filters", f"HEAD:{path}")

    def add_uncommitted(self, name="2026-12-10-0800-e-00000001.md", text=OTHER):
        """Another session's capture, written but not committed."""
        path = self.store / INBOX / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return f"{INBOX}/{name}"

    def snapshot(self):
        return (self.git("rev-parse", "HEAD"), self.git("write-tree"),
                hashlib.sha1(repr(sorted(tree_bytes(self.store).items())).encode()).hexdigest())

    def slow_signing_shim(self):
        """gpg.program standing in for a PIN prompt that times out while another
        session captures: it writes a capture file of its own, then fails."""
        shim = self.sb.root / "gpg-slow-fail"
        other = self.store / INBOX / "2026-12-10-1000-e-0000000a.md"
        shim.write_text(f"#!/bin/sh\nmkdir -p '{other.parent}'\n"
                        f"printf '%s' '{OTHER}' > '{other}'\n"
                        "echo 'gpg: signing failed: Operation cancelled' >&2\nexit 2\n",
                        encoding="utf-8")
        shim.chmod(0o755)
        self.git("config", "gpg.program", str(shim))
        self.git("config", "commit.gpgsign", "true")
        return other


class Commit(CaptureCase):
    def test_another_sessions_file_stays_uncommitted_and_mine_is_committed_alone(self):
        other = self.add_uncommitted()
        rc, doc = self.write("mine", "--about", "project-x", "--commit")
        self.assertEqual((rc, doc["ok"], doc["verb"]), (0, True, "capture"))
        (path,) = doc["paths"]
        self.assertRegex(path, rf"^{INBOX}/2026-12-10-1200-e-[0-9a-f]{{8}}\.md$")
        self.assertEqual(doc["commit"]["message"], "raw: 1 file")
        self.assertTrue(doc["notes"][0].startswith("entry e-"))
        self.assertEqual(self.head_text(path),
                         '---\ncaptured: 2026-12-10 12:00\nabout: "[[project-x]]"\n---\nmine\n')
        self.assertNotIn(other, self.head_files())
        self.assertEqual(self.git("status", "--porcelain", "--", other).strip(), f"?? {other}")
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "raw: 1 file")
        self.assertEqual(self.git("diff", "--name-only", "HEAD~1", "HEAD").split(), [path])

    def test_the_entry_and_path_are_data_in_ids_and_the_ones_the_inbox_reads(self):
        rc, doc = self.write("mine", "--item", "projects/project-x.md", "--from", "today",
                             "--commit")
        e = self.entry("mine")
        self.assertEqual(doc["ids"], {"entry": e["id"], "path": e["path"]})
        self.assertEqual(doc["notes"], [f"entry {e['id']}"])
        self.assertEqual((e["item"], e["from"], e["committed"]),
                         ("projects/project-x.md", "today", True))
        self.assertEqual([a["key"] for a in e["actions"]], ["file", "drop"])
        rc, dropped = self.write("--drop", doc["ids"]["entry"])
        self.assertEqual(dropped["ids"], doc["ids"])

    def test_the_same_capture_in_the_same_minute_is_refused_as_immutable(self):
        self.write("mine", "--commit")
        before = self.snapshot()
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "immutable"))
        self.assertEqual(self.snapshot(), before)

    def test_the_text_given_twice_is_refused_as_the_plain_path_does(self):
        before = self.snapshot()
        rc, doc = self.write("positional", "--text", "option", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "invalid"))
        self.assertIn("give the text once", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_the_staged_blob_is_ciphertext(self):
        rc, doc = self.write("mine", "--commit")
        blob = self.sb.run(["git", "-C", self.store, "cat-file", "blob", f"HEAD:{doc['paths'][0]}"],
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
        self.assertEqual(self.head_text(path), "line one\nline two\n")
        before = self.snapshot()
        rc, again = self.write("--title", "call-notes", "--text", "other", "--commit")
        self.assertEqual((rc, again["refusal"]["code"]), (1, "immutable"))
        self.assertEqual(self.snapshot(), before)

    def test_a_raw_capture_may_be_about_a_page(self):
        rc, doc = self.write("--title", "call-notes", "--about", "project-x", "--text", "body",
                             "--commit")
        self.assertEqual(rc, 0, doc)
        self.assertEqual(self.head_text(doc["paths"][0]),
                         '---\nabout: "[[project-x]]"\n---\nbody\n')

    def test_an_empty_raw_file_name_is_refused_and_changes_nothing(self):
        before = self.snapshot()
        rc, doc = self.write("--title", "", "--text", "line one\nline two", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "invalid"))
        self.assertIn("--title needs a file name", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_a_failed_signing_leaves_the_store_as_before(self):
        shim = self.sb.root / "gpg-fail"
        shim.write_text("#!/bin/sh\necho 'gpg: signing failed: no secret key' >&2\nexit 2\n",
                        encoding="utf-8")
        shim.chmod(0o755)
        self.git("config", "gpg.program", str(shim))
        self.git("config", "commit.gpgsign", "true")
        self.add_uncommitted()
        before = self.snapshot()
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        self.assertEqual(self.snapshot(), before)

    def test_a_refused_capture_keeps_what_another_session_captured_meanwhile(self):
        other = self.slow_signing_shim()
        head, tree = self.git("rev-parse", "HEAD"), self.git("write-tree")
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        self.assertEqual(other.read_text(encoding="utf-8"), OTHER)
        self.assertEqual([f.name for f in (self.store / INBOX).glob("*-e-*.md")
                          if "mine" in f.read_text(encoding="utf-8")], [])
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("write-tree")), (head, tree))
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_a_refused_drop_puts_the_file_back_and_keeps_the_other_capture(self):
        self.write("first", "--commit")
        self.write("second", "--commit")
        first = self.entry("first")
        before = (self.store / first["path"]).read_bytes()
        other = self.slow_signing_shim()
        rc, doc = self.write("--drop", first["id"])
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        self.assertEqual((self.store / first["path"]).read_bytes(), before)
        self.assertTrue(other.is_file())
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertIn(first["path"], self.head_files())

    def test_a_refused_first_capture_keeps_the_file_another_session_wrote_to_the_new_folder(self):
        for f in self.head_files():
            self.git("rm", "-q", "-f", f)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "raw: 2 files")
        self.assertFalse((self.store / INBOX).exists())
        other = self.slow_signing_shim()
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        self.assertEqual([f.name for f in (self.store / INBOX).iterdir()], [other.name])

    def test_a_refused_first_capture_leaves_no_empty_folder_behind(self):
        for f in self.head_files():
            self.git("rm", "-q", "-f", f)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "raw: 2 files")
        self.git("config", "gpg.program", "/usr/bin/false")
        self.git("config", "commit.gpgsign", "true")
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
        self.assertFalse((self.store / INBOX).exists())

    def test_a_staged_change_of_another_session_refuses_and_changes_nothing(self):
        self.git("rm", "-q", "--cached", "projects/project-y.md")
        before = self.snapshot()
        rc, doc = self.write("mine", "--commit")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "staged"))
        self.assertEqual(self.snapshot(), before)

    def test_a_raw_capture_meets_the_same_preconditions_as_an_inbox_capture(self):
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
        self.assertRegex(r.stdout, r"raw/inbox/2026-12-10-1200-e-[0-9a-f]{8}\.md ← entry e-")
        self.assertRegex(r.stdout, r"committed [0-9a-f]{8}  raw: 1 file")


class Filing(CaptureCase):
    """What a session does with a capture: file it into a page and `git rm` the file, both
    committed through `brain commit`; the file itself is never edited."""

    def test_filing_a_capture_commits_the_page_and_the_deletion_together(self):
        rc, doc = self.write("note for the plan", "--about", "project-x", "--commit")
        path = doc["paths"][0]
        page = self.store / "projects" / "project-x.md"
        page.write_text(page.read_text(encoding="utf-8") + "\n- note for the plan\n",
                        encoding="utf-8")
        self.git("rm", "-q", path)
        r = self.b("commit", "projects/project-x.md", path)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn(path, self.head_files())
        self.assertEqual(self.git("diff", "--name-status", "HEAD~1", "HEAD", "--", path).split(),
                         ["D", path])

    def test_an_in_place_edit_of_a_capture_is_refused_by_the_gate(self):
        rc, doc = self.write("note", "--commit")
        path = doc["paths"][0]
        (self.store / path).write_text("---\ncaptured: 2026-12-10 12:00\n---\nedited\n",
                                       encoding="utf-8")
        before = self.git("rev-parse", "HEAD")
        r = self.b("commit", path)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("raw/ is immutable", r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_check_judges_the_capture_files(self):
        path = self.add_uncommitted("2026-12-10-0800-e-00000001.md", "no frontmatter\n")
        r = self.b("check")
        self.assertIn(f"warning: {path}: the id in its name is not the hash of its content",
                      r.stderr)
        self.assertIn("no frontmatter", r.stderr)
        # the gate (a commit that adds one) refuses what check only warns about
        self.git("add", path)
        r = self.b("commit", path)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"{path}: no frontmatter", r.stderr)


class Drop(CaptureCase):
    def test_a_drop_deletes_exactly_that_file_and_keeps_another_sessions(self):
        other = self.add_uncommitted()
        self.write("mine", "--commit")
        e = self.entry("mine")
        rc, doc = self.write("--drop", e["id"])
        self.assertEqual((rc, doc["ok"], doc["paths"]), (0, True, [e["path"]]))
        self.assertEqual(doc["commit"]["message"], "raw: 1 file")
        self.assertNotIn(e["path"], self.head_files())
        self.assertFalse((self.store / e["path"]).exists())
        self.assertTrue((self.store / other).is_file())
        self.assertEqual(self.git("diff", "--name-status", "HEAD~1", "HEAD").split(),
                         ["D", e["path"]])

    def test_a_second_drop_of_the_same_capture_is_not_found(self):
        self.write("mine", "--commit")
        eid = self.entry("mine")["id"]
        self.write("--drop", eid)
        before = self.snapshot()
        rc, doc = self.write("--drop", eid)
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "not_found"))
        self.assertIn("already filed or removed", doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_a_capture_that_is_not_committed_cannot_be_dropped(self):
        path = self.add_uncommitted("2026-12-10-0800-e-00000001.md")
        before = self.snapshot()
        rc, doc = self.write("--drop", "e-00000001")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "dirty"))
        self.assertIn(path, doc["refusal"]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_a_capture_a_session_is_editing_is_not_dropped(self):
        self.write("mine", "--commit")
        e = self.entry("mine")
        (self.store / e["path"]).write_text("---\ncaptured: 2026-12-10 12:00\n---\nmine!\n",
                                            encoding="utf-8")
        before = self.snapshot()
        rc, doc = self.write("--drop", e["id"])
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "dirty"))
        self.assertEqual(self.snapshot(), before)

    def test_a_capture_whose_file_is_gone_is_not_found(self):
        self.write("mine", "--commit")
        e = self.entry("mine")
        (self.store / e["path"]).unlink()
        rc, doc = self.write("--drop", e["id"])
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "not_found"))

    def test_a_malformed_id_is_invalid(self):
        rc, doc = self.write("--drop", "not-an-id")
        self.assertEqual((rc, doc["refusal"]["code"]), (1, "invalid"))

    def test_the_last_file_of_the_folder_goes_and_the_next_capture_makes_it_again(self):
        for e in self.inbox():
            self.assertEqual(self.write("--drop", e["id"])[0], 0)
        self.assertFalse((self.store / INBOX).exists())
        rc, doc = self.write("again", "--commit")
        self.assertEqual(rc, 0, doc)


if __name__ == "__main__":
    unittest.main()
