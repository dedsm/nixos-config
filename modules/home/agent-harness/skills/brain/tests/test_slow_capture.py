"""Slow tier: `capture --commit` and `--drop` on a real, encrypted store (design v22):
each commits only its own file, another session's uncommitted capture files stay in the
working tree and out of every commit, the staged blob is ciphertext, a refusal changes
nothing, and filing (a `git rm` of the file) goes through `brain commit` while an
in-place edit is refused by the gate."""

from __future__ import annotations

import hashlib
import json
import unittest

from fixture import SandboxCase, budget, git_dates, require_tools, tclock, tree_bytes

DAY = "2026-12-10"
INBOX = "raw/inbox"
HEADER = b"\x00GITCRYPT\x00"
OTHER = "---\ncaptured: 2026-12-10 08:00\n---\nother session\n"
NOTE1 = ("--title", "note1", "--text", "a pasted note", "--commit")


class CaptureCase(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp3c", variant="full")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, store=None, **kw):
        env = {**self.env, **({"BRAIN_DIR": str(store)} if store else {})}
        return self.sb.brain(*args, extra=env, **kw)

    def write(self, *argv, store=None):
        """(exit code, brain.write/1 document) of `brain capture ARGV --json` (its
        schema is checked by the fixture)."""
        r = self.b("capture", *argv, "--json", store=store)
        return r.returncode, json.loads(r.stdout)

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
        """HEAD, the index's tree, every working file and the status."""
        return (self.git("rev-parse", "HEAD"), self.git("write-tree"),
                hashlib.sha1(repr(sorted(tree_bytes(self.store).items())).encode()).hexdigest(),
                self.git("status", "--porcelain", "--untracked-files=all"))

    def assert_refused(self, code, argv, says=None, remedy=None, store=None):
        """`capture ARGV` is refused with `code` and changes nothing."""
        before = self.snapshot() if store is None else None
        rc, doc = self.write(*argv, store=store)
        ref = doc["refusal"]
        self.assertEqual((rc, doc["ok"], ref and ref["code"]), (1, False, code), ref)
        self.assertEqual((doc["commit"], doc["paths"]), (None, []))
        if says:
            self.assertIn(says, ref["message"])
        if remedy:
            self.assertIn(remedy, ref["remedy"] or "")
        if store is None:
            self.assertEqual(self.snapshot(), before, f"{argv}: a refusal changed the store")
        return ref

    def signing(self, script):
        """Sign every commit with `script` as gpg (a shim); the undo."""
        shim = self.sb.root / f"gpg-{hashlib.sha1(script.encode()).hexdigest()[:8]}"
        shim.write_text(script, encoding="utf-8")
        shim.chmod(0o755)
        self.git("config", "gpg.program", str(shim))
        self.git("config", "commit.gpgsign", "true")

        def undo():
            self.git("config", "--unset", "gpg.program")
            self.git("config", "--unset", "commit.gpgsign")
        return undo

    def slow_signing_shim(self):
        """gpg.program standing in for a PIN prompt that times out while another
        session captures: it writes a capture file of its own, then fails."""
        other = self.store / INBOX / "2026-12-10-1000-e-0000000a.md"
        self.signing(f"#!/bin/sh\nmkdir -p '{other.parent}'\n"
                     f"printf '%s' '{OTHER}' > '{other}'\n"
                     "echo 'gpg: signing failed: Operation cancelled' >&2\nexit 2\n")
        return other

    def remove_inbox_without_hooks(self, paths):
        """Commit the removal of `paths` without the hooks (a quick setup step:
        the drop path has its own tests)."""
        for f in paths:
            self.git("rm", "-q", "-f", f)
        if len(paths) == 1:
            self.git("-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "commit", "-q",
                     "-m", "raw: 1 file")
        else:
            self.git("-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "commit", "-q",
                     "-m", "raw: 2 files")


class Commit(CaptureCase):
    @budget(5, "a capture and its drop: two commits through the real gate and the hooks (about 1 s a commit over git-crypt), and two refusals")
    def test_a_capture_and_its_drop_commit_only_their_own_file(self):
        other = self.add_uncommitted()
        rc, doc = self.write("mine", "--about", "project-x", "--item", "projects/project-x.md",
                             "--from", "today", "--commit")
        (path,) = doc["paths"] or [None]
        with self.subTest("my capture is committed alone, with a generated message"):
            self.assertEqual((rc, doc["ok"], doc["verb"]), (0, True, "capture"), doc["refusal"])
            self.assertRegex(path, rf"^{INBOX}/2026-12-10-1200-e-[0-9a-f]{{8}}\.md$")
            self.assertEqual(doc["commit"]["message"], "raw: 1 file")
            self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "raw: 1 file")
            self.assertEqual(self.git("diff", "--name-only", "HEAD~1", "HEAD").split(), [path])
            self.assertEqual(self.head_text(path),
                             '---\ncaptured: 2026-12-10 12:00\nabout: "[[project-x]]"\n'
                             'item: projects/project-x.md\nfrom: today\n---\nmine\n')
        with self.subTest("the staged blob is ciphertext"):
            blob = self.sb.run(["git", "-C", self.store, "cat-file", "blob", f"HEAD:{path}"],
                               text=False, check=True).stdout
            self.assertTrue(blob.startswith(HEADER))
        with self.subTest("another session's capture stays uncommitted"):
            self.assertNotIn(other, self.head_files())
            self.assertEqual(self.git("status", "--porcelain", "--", other).strip(), f"?? {other}")
        with self.subTest("the entry and path are data in ids, and the ones the inbox reads"):
            e = self.entry("mine")
            self.assertEqual(doc["ids"], {"entry": e["id"], "path": e["path"]})
            self.assertEqual(doc["notes"], [f"entry {e['id']}"])
            self.assertEqual((e["item"], e["from"], e["committed"]),
                             ("projects/project-x.md", "today", True))
            self.assertEqual([a["key"] for a in e["actions"]], ["file", "drop"])
        with self.subTest("the same capture in the same minute is refused as immutable"):
            self.assert_refused("immutable", ("mine", "--about", "project-x", "--item",
                                              "projects/project-x.md", "--from", "today",
                                              "--commit"), "already exists")
        eid = doc["ids"]["entry"]
        rc, dropped = self.write("--drop", eid)
        with self.subTest("a drop deletes exactly that file and keeps another session's"):
            self.assertEqual((rc, dropped["ok"], dropped["paths"]), (0, True, [path]),
                             dropped["refusal"])
            self.assertEqual(dropped["commit"]["message"], "raw: 1 file")
            self.assertEqual(dropped["ids"], doc["ids"])
            self.assertNotIn(path, self.head_files())
            self.assertFalse((self.store / path).exists())
            self.assertTrue((self.store / other).is_file())
            self.assertEqual(self.git("diff", "--name-status", "HEAD~1", "HEAD").split(),
                             ["D", path])
        with self.subTest("a second drop of the same capture is not found"):
            self.assert_refused("not_found", ("--drop", eid), "already filed or removed")

    @budget(3, "one commit through the real gate and the hooks, and a refusal")
    def test_a_named_raw_capture_is_committed_and_immutable(self):
        rc, doc = self.write("--title", "call-notes", "--about", "project-x", "--text",
                             "line one\nline two", "--commit")
        path = f"raw/{DAY}-call-notes.md"
        self.assertEqual((rc, doc["paths"]), (0, [path]), doc["refusal"])
        self.assertEqual(self.head_text(path),
                         '---\nabout: "[[project-x]]"\n---\nline one\nline two\n')
        self.assert_refused("immutable", ("--title", "call-notes", "--text", "other", "--commit"),
                            "already exists")


@budget(8, "about fifteen refusals on one store, each a CLI run and the snapshot's git calls (a refusal leaves the store byte-identical, so one store serves every row), a clone and a plain store")
class Refusals(CaptureCase):
    def test_every_refusal_leaves_the_store_byte_identical(self):
        other = self.add_uncommitted()          # another session's, never committed
        seed = self.inbox()[0]                  # a committed capture
        seed_file = self.store / seed["path"]
        seed_bytes = seed_file.read_bytes()
        base = self.snapshot()

        def failing_signer():
            return self.signing("#!/bin/sh\necho 'gpg: signing failed: no secret key' >&2\n"
                                "exit 2\n")

        def foreign_staged():
            self.git("rm", "-q", "--cached", "projects/project-y.md")
            return lambda: self.git("reset", "-q")

        def no_hooks():
            hook = self.store / ".git" / "hooks" / "pre-commit"
            data, mode = hook.read_bytes(), hook.stat().st_mode

            def undo():
                hook.write_bytes(data)
                hook.chmod(mode)
            hook.unlink()
            return undo

        def seed_edited():
            seed_file.write_text("---\ncaptured: 2026-12-10 12:00\n---\nmine!\n", encoding="utf-8")
            return lambda: seed_file.write_bytes(seed_bytes)

        def seed_gone():
            seed_file.unlink()
            return lambda: seed_file.write_bytes(seed_bytes)

        # (behaviour, setup, argv, code, the message says, the remedy says)
        for what, setup, argv, code, says, remedy in (
                ("the text given twice, as the plain path refuses it", None,
                 ("positional", "--text", "option", "--commit"), "invalid", "give the text once",
                 None),
                ("an unknown about ref", None, ("mine", "--about", "no-such-page", "--commit"),
                 "not_found", None, None),
                ("an empty raw file name", None,
                 ("--title", "", "--text", "line one\nline two", "--commit"), "invalid",
                 "--title needs a file name", None),
                ("a failed signing", failing_signer, ("mine", "--commit"), "sign",
                 "no secret key", None),
                ("another session's staged change", foreign_staged, ("mine", "--commit"),
                 "staged", "projects/project-y.md", None),
                ("a raw capture meets the same preconditions: a staged change",
                 foreign_staged, NOTE1, "staged", "projects/project-y.md", None),
                ("a raw capture meets the same preconditions: missing hooks", no_hooks, NOTE1,
                 "hooks", None, "brain hooks --install"),
                ("a capture that is not committed cannot be dropped", None,
                 ("--drop", "e-00000001"), "dirty", other, None),
                ("a malformed id", None, ("--drop", "not-an-id"), "invalid", None, None),
                ("a capture a session is editing is not dropped", seed_edited,
                 ("--drop", seed["id"]), "dirty", seed["path"], None),
                ("a capture whose file is gone", seed_gone, ("--drop", seed["id"]), "not_found",
                 None, None)):
            with self.subTest(what):
                undo = setup() if setup else None
                try:
                    self.assert_refused(code, argv, says, remedy)
                finally:
                    if undo:
                        undo()
                self.assertEqual(self.snapshot(), base, f"{what}: the row's undo left a change")
        self.assertEqual((self.store / other).read_text(encoding="utf-8"), OTHER)
        with self.subTest("a raw capture in a locked store is locked, with the unlock remedy"):
            clone = self.sb.root / "clone"
            self.sb.run(["git", "clone", "-q", self.store, clone], check=True)
            self.b("hooks", "--install", store=clone)
            self.assert_refused("locked", NOTE1, remedy="brain encrypt --unlock", store=clone)
            self.assertFalse(list((clone / "raw").glob("*note1*")))
        with self.subTest("a plain store refuses with a document"):
            plain = self.sb.mkstore("pl", plain=True)
            self.assert_refused("plain", ("mine", "--commit"), store=plain)

    @budget(6, "four refused commits (each through the hooks up to the signing), and a commit without hooks")
    def test_a_refused_write_keeps_what_another_session_wrote_meanwhile(self):
        """The signing shim stands in for a PIN prompt during which another
        session captures: the rollback puts back this write and only this one."""
        other = self.slow_signing_shim()
        head, tree = self.git("rev-parse", "HEAD"), self.git("write-tree")

        def unchanged(what):
            self.assertEqual((self.git("rev-parse", "HEAD"), self.git("write-tree")), (head, tree),
                             what)
            self.assertEqual(self.git("diff", "--cached", "--name-only"), "", what)

        with self.subTest("a refused capture keeps the other capture"):
            rc, doc = self.write("mine", "--commit")
            self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
            self.assertEqual(other.read_text(encoding="utf-8"), OTHER)
            self.assertEqual([f.name for f in (self.store / INBOX).glob("*-e-*.md")
                              if "mine" in f.read_text(encoding="utf-8")], [])
            unchanged("a refused capture")
            other.unlink()
        with self.subTest("a refused drop puts the file back and keeps the other capture"):
            seed = self.inbox()[0]
            before = (self.store / seed["path"]).read_bytes()
            rc, doc = self.write("--drop", seed["id"])
            self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
            self.assertEqual((self.store / seed["path"]).read_bytes(), before)
            self.assertTrue(other.is_file())
            self.assertIn(seed["path"], self.head_files())
            unchanged("a refused drop")
            other.unlink()
        self.remove_inbox_without_hooks(self.head_files())
        self.assertFalse((self.store / INBOX).exists(), "setup: the inbox folder is gone")
        head, tree = self.git("rev-parse", "HEAD"), self.git("write-tree")
        with self.subTest("a refused first capture keeps the file another session wrote to the "
                          "new folder"):
            rc, doc = self.write("mine", "--commit")
            self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
            self.assertEqual([f.name for f in (self.store / INBOX).iterdir()], [other.name])
            unchanged("a refused first capture")
            other.unlink()
            (self.store / INBOX).rmdir()
        with self.subTest("a refused first capture leaves no empty folder behind"):
            self.git("config", "gpg.program", "/usr/bin/false")
            rc, doc = self.write("mine", "--commit")
            self.assertEqual((rc, doc["refusal"]["code"]), (1, "sign"))
            self.assertFalse((self.store / INBOX).exists())
            unchanged("a refused first capture, nobody else writing")


@budget(5, "a commit through the real gate and the hooks, and two commits the gate refuses")
class Filing(CaptureCase):
    """What a session does with a capture: file it into a page and `git rm` the file, both
    committed through `brain commit`; the file itself is never edited."""

    def test_a_capture_is_filed_through_brain_commit_and_never_edited(self):
        seed = self.inbox()[0]
        path = seed["path"]
        head = self.git("rev-parse", "HEAD")
        with self.subTest("an in-place edit of a capture is refused by the gate"):
            original = (self.store / path).read_bytes()
            (self.store / path).write_text("---\ncaptured: 2026-12-10 12:00\n---\nedited\n",
                                           encoding="utf-8")
            r = self.b("commit", path)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("raw/ is immutable", r.stderr)
            self.assertEqual(self.git("rev-parse", "HEAD"), head)
            self.git("reset", "-q", "--", path)         # the refused commit left it staged
            (self.store / path).write_bytes(original)
        with self.subTest("check warns about a malformed capture file and the gate refuses it"):
            bad = self.add_uncommitted("2026-12-10-0800-e-00000001.md", "no frontmatter\n")
            r = self.b("check")
            self.assertIn(f"warning: {bad}: the id in its name is not the hash of its content",
                          r.stderr)
            self.assertIn("no frontmatter", r.stderr)
            self.git("add", bad)
            r = self.b("commit", bad)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn(f"{bad}: no frontmatter", r.stderr)
            self.assertEqual(self.git("rev-parse", "HEAD"), head)
            self.git("rm", "-q", "-f", "--cached", bad)
            (self.store / bad).unlink()
        with self.subTest("filing commits the page and the deletion together"):
            page = self.store / "projects" / "project-x.md"
            page.write_text(page.read_text(encoding="utf-8") + f"\n- {seed['text']}\n",
                            encoding="utf-8")
            self.git("rm", "-q", path)
            r = self.b("commit", "projects/project-x.md", path)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn(path, self.head_files())
            self.assertEqual(self.git("diff", "--name-status", "HEAD~1", "HEAD", "--", path).split(),
                             ["D", path])


class Drop(CaptureCase):
    @budget(4, "a drop and a capture: two commits through the real gate and the hooks, and a commit without hooks")
    def test_the_last_file_of_the_folder_goes_and_the_next_capture_makes_it_again(self):
        first, last = self.inbox()
        self.remove_inbox_without_hooks([first["path"]])
        rc, doc = self.write("--drop", last["id"])
        self.assertEqual(rc, 0, doc["refusal"])
        self.assertFalse((self.store / INBOX).exists(), "the drop of the last file")
        r = self.b("capture", "again", "--commit")
        self.assertEqual(r.returncode, 0, r.stderr)
        # without --json: the lines a person reads
        self.assertRegex(r.stdout, r"raw/inbox/2026-12-10-1200-e-[0-9a-f]{8}\.md ← entry e-")
        self.assertRegex(r.stdout, r"committed [0-9a-f]{8}  raw: 1 file")
        self.assertEqual(len(self.head_files()), 1)


if __name__ == "__main__":
    unittest.main()
