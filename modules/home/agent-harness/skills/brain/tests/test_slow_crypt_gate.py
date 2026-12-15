"""Slow tier: the encryption gate on a real store (G2–G7 in `check --staged`,
G6 in the commit-msg hook), P1 at push time (the pre-push hook, and the
post-commit hook that pushes), and `encrypt --status --deep`. Every bypass the
lab found is staged at once and each rule's message asserted from one gate
run (the gate collects every finding); the per-line P1 decisions (a deletion,
a tag, a locked or plain checkout) are test_fast_encryption.PrePushLines."""

from __future__ import annotations

import unittest

from fixture import budget
from test_slow_encryption import HEADER, StoreCase, page

ZERO = "0" * 40
OLDER_GITATTRIBUTES = b"* filter=git-crypt diff=git-crypt\n"
MARKERS = "<<<<<<< ours\nmine\n=======\ntheirs\n>>>>>>> theirs\n"


class GateCase(StoreCase):
    def gate(self, extra=None):
        return self.b("check", "--staged", extra=extra)

    def refused(self, *texts, extra=None):
        r = self.gate(extra=extra)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for text in texts:
            self.assertIn(text, r.stderr)
        return r

    def raw(self, data: bytes) -> str:
        """A blob written as is, past every filter (`hash-object --no-filters`)."""
        return self.sb.run([self.git_bin, "-C", self.store, "hash-object", "-w", "--no-filters",
                            "--stdin"], input_text=data, text=False, check=True
                           ).stdout.decode().strip()

    def stage_raw(self, path: str, data: bytes, mode: str = "100644") -> None:
        self.git("update-index", "--add", "--cacheinfo", f"{mode},{self.raw(data)},{path}")

    def past_the_filter(self, *paths) -> None:
        """`git add` with the clean filter overridden: plaintext in the index."""
        self.git("-c", "filter.git-crypt.clean=cat", "-c", "filter.git-crypt.required=false",
                 "add", *paths)

    def hookless_commit(self, *args) -> None:
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify", *args)


class Bypasses(GateCase):
    """G2 (every staged file but the fixed ones is a regular ciphertext file),
    G3 (each changed entry decrypts, to something not ciphertext and not
    empty) and G5 (no attribute source but the root `.gitattributes` and
    git-crypt's), all staged together: the gate reports every one of them and
    stops before the content rules (G7 is FailsClosed's)."""

    @budget(3, "fourteen bypasses staged through git and git-crypt, and the gate's decrypting "
               "read of each")
    def test_every_bypass_is_refused_with_its_message(self):
        # G2
        self.put("projects/p1.md", page("P1"))
        self.past_the_filter("projects/p1.md")
        self.stage_raw("projects/p2.md", b"plain\n")
        (self.store / "projects" / "link.md").symlink_to("../PERSONAL.md")
        self.git("add", "projects/link.md")
        self.git("update-index", "--add", "--cacheinfo",
                 f"160000,{self.git('rev-parse', 'HEAD').stdout.strip()},vendor")
        # G2 and G5: a nested .gitattributes and info/attributes switch the filter off
        self.put("raw/.gitattributes", "* !filter !diff\n")
        self.put("raw/2026-12-09-a.md", "doc\n")
        self.git("add", "raw/2026-12-09-a.md")
        info = self.store / ".git" / "info" / "attributes"
        info.parent.mkdir(exist_ok=True)
        info.write_text("resources/** !filter !diff\n", encoding="utf-8")
        self.put("resources/2026-12-09-b.md", "doc\n")
        self.git("add", "resources/2026-12-09-b.md")
        # G3: what an edit in a locked checkout stages (the header still there),
        # a working file encrypted twice, an empty file, an empty `.gitkeep`
        self.stage_raw("PERSONAL.md", self.blob("HEAD:PERSONAL.md") + b"appended\n")
        (self.store / "README.md").write_bytes(self.blob("HEAD:README.md"))
        self.git("add", "README.md")
        self.put("projects/empty.md", "")
        (self.store / "projects" / ".gitkeep").write_bytes(b"")
        self.git("add", "projects/empty.md", "projects/.gitkeep")
        # G5: one in the index, a case variant in the working tree, attr.tree, GIT_ATTR_SOURCE
        self.stage_raw("areas/.gitattributes", b"# nothing\n")
        self.put("sub/.GitAttributes", "* !filter\n")
        tree = self.git("rev-parse", "HEAD^{tree}").stdout.strip()
        self.git("config", "attr.tree", tree)
        head, index = self.git("rev-parse", "HEAD").stdout, (self.store / ".git" / "index"
                                                             ).read_bytes()
        r = self.gate(extra={"GIT_ATTR_SOURCE": "HEAD"})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for why, text in (
                ("G2: a filter overridden at add", "projects/p1.md: staged in plaintext"),
                ("G2: hash-object without filters", "projects/p2.md: staged in plaintext"),
                ("G2: a symlink", "projects/link.md: not a regular file (symlinks and submodules"),
                ("G2: a gitlink", "vendor: not a regular file (symlinks and submodules"),
                ("G2: under a nested .gitattributes", "raw/2026-12-09-a.md: staged in plaintext"),
                ("G2: under info/attributes", "resources/2026-12-09-b.md: staged in plaintext"),
                ("G3: ciphertext with plaintext appended", "PERSONAL.md: does not decrypt"),
                ("G3: a working file encrypted twice", "README.md: encrypted twice"),
                ("G3: an empty file", "projects/empty.md: empty"),
                ("G3: an empty .gitkeep", "projects/.gitkeep: empty"),
                ("G3: an empty .gitkeep's remedy", "`brain normalize` fills an empty `.gitkeep`"),
                ("G5: a nested .gitattributes in the working tree",
                 "raw/.gitattributes: an attribute file besides the root .gitattributes "
                 "(in the working tree)"),
                ("G5: a nested .gitattributes in the index",
                 "areas/.gitattributes: an attribute file besides the root .gitattributes "
                 "(in the index)"),
                ("G5: a case variant", "sub/.GitAttributes: an attribute file besides"),
                ("G5: info/attributes", "info/attributes holds an attribute line"),
                ("G5: attr.tree", f"attr.tree is set ({tree})"),
                ("G5: GIT_ATTR_SOURCE", "GIT_ATTR_SOURCE is set")):
            with self.subTest(why):
                self.assertIn(text, r.stderr)
        with self.subTest("the refusal changed nothing"):
            self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)
            self.assertEqual((self.store / ".git" / "index").read_bytes(), index)

    @budget(2, "four files staged through git-crypt, a diff through its textconv, the gate")
    def test_what_the_gate_lets_through(self):
        """Comments in info/attributes, a core.attributesFile (the root
        `.gitattributes` outranks it: the blob is still ciphertext, lab-v5 8),
        and a binary capture, whose textconv diff shows `+` lines (G7 and the
        state lint read `*.md` only)."""
        info = self.store / ".git" / "info" / "attributes"
        info.parent.mkdir(exist_ok=True)
        info.write_text("# comments only\n\n", encoding="utf-8")
        attrs = self.sb.root / "attrs"
        attrs.write_text("* !filter !diff\n", encoding="utf-8")
        self.git("config", "core.attributesFile", str(attrs))
        self.put("raw/2026-12-09-a.md", "doc\n")
        (self.store / "raw" / "2026-12-09-scan.bin").write_bytes(b"\x00\x01scan\xff\n<<<<<<< x\n")
        self.git("add", "raw/2026-12-09-a.md", "raw/2026-12-09-scan.bin")
        with self.subTest("core.attributesFile cannot switch the filter off"):
            self.assertTrue(self.blob(":raw/2026-12-09-a.md").startswith(HEADER))
        with self.subTest("a binary capture shows text hunks"):
            diff = self.sb.run([self.git_bin, "-C", self.store, "diff", "--cached", "--textconv",
                                "--", "raw/2026-12-09-scan.bin"], text=False, check=True).stdout
            self.assertNotIn(b"Binary files", diff)
            self.assertIn(b"\n+<<<<<<< x", diff)
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stderr)


class FailsClosed(GateCase):
    """G7 reads the added lines of the staged blob, not the working file, of a
    page whose name git C-quotes (it once checked nothing for one); a git read
    the gate needs that fails is an error naming the failure, never an empty
    result that lets the commit through."""

    @budget(4, "a commit past the hooks, then five gate runs over a staged page, four of them "
               "with a git read failing")
    def test_the_staged_blob_is_judged_and_a_failing_read_refuses(self):
        quoted = "projects/\u00e9t\u00e9.md"
        self.put(quoted, page("Summer"))
        self.git("add", quoted)
        self.hookless_commit("-m", "projects: 1 file")
        self.put(quoted, page("Summer") + MARKERS)
        self.git("add", quoted)
        self.put(quoted, page("Summer") + "resolved\n")
        with self.subTest("G7 judges the staged blob of a page whose name git quotes"):
            self.refused(f"{quoted}: unresolved conflict markers")
        for word, texts in (("ls-files", ("simulated ls-files failure",)),
                            ("--batch", ("simulated --batch failure",)),
                            ("-U0", (f"cannot read the staged diff of {quoted}",
                                     "simulated -U0 failure"))):
            with self.subTest(f"git failing at {word}"):
                self.refused(*texts, extra=self.failing_git(word))
        with self.subTest("a textconv that fails is an error, not no lines"):
            fail = self.sb.root / "fail-textconv"
            fail.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            fail.chmod(0o755)
            self.git("config", "diff.git-crypt.textconv", f"{fail} diff")
            self.refused(f"cannot read the staged diff of {quoted}")


class NoVerify(GateCase):
    @budget(3, "a commit past the gate, then one refused by it (about 1 s a commit)")
    def test_a_no_verify_plaintext_commit_blocks_the_next_commit(self):
        self.put("projects/leak.md", page("Leak"))
        self.past_the_filter("projects/leak.md")
        self.hookless_commit("-m", "projects: 1 file")
        head = self.git("rev-parse", "HEAD").stdout
        self.ok("new", "project", "p9", "--status", "active")
        r = self.b("commit", "projects/p9.md")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("projects/leak.md: staged in plaintext", r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)


class Messages(GateCase):
    """G6 in the commit-msg hook: a merge commit's message is not generated."""

    @budget(2, "two commits past the hooks, then a merge the commit-msg hook refuses")
    def test_a_merge_commit_is_refused(self):
        self.git("checkout", "-q", "-b", "side")
        self.hookless_commit("--allow-empty", "-m", "projects: 1 file")
        self.git("checkout", "-q", "main")
        self.hookless_commit("--allow-empty", "-m", "goals: 1 file")
        head = self.git("rev-parse", "HEAD").stdout
        r = self.git("merge", "--no-ff", "--no-edit", "side", check=False)
        self.assertG6Refused(r)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)


class PushCase(GateCase):
    def setUp(self):
        super().setUp()
        self.remote = self.sb.empty_repo(self.sb.root / "remote.git", bare=True)
        self.git("remote", "add", "origin", str(self.remote))
        # the remote's starting point: no P1 run (it has its own tests)
        self.git("push", "-q", "--no-verify", "-u", "origin", "main")

    def remote_head(self, ref="main") -> str:
        return self.git("rev-parse", ref, store=self.remote).stdout.strip()

    def plumb(self, files: dict, ref: str, parent: str = "HEAD") -> str:
        """A commit of `files` ({path: raw bytes}) on top of `parent`, made with
        plumbing (no filter, no hook, the working tree untouched), at `ref`."""
        env = {"GIT_INDEX_FILE": str(self.sb.root / "plumb.index")}
        self.git("read-tree", parent, extra=env)
        for path, data in files.items():
            self.git("update-index", "--add", "--cacheinfo", f"100644,{self.raw(data)},{path}",
                     extra=env)
        tree = self.git("write-tree", extra=env).stdout.strip()
        sha = self.git("commit-tree", tree, "-p", parent, "-m", "projects: 1 file").stdout.strip()
        self.git("update-ref", ref, sha)
        return sha

    def released(self, *data: bytes):
        """A setup that adds `data`'s blob ids to `.gitattributes`'s released set."""
        def inject(mod):
            ids = {mod._git_blob_id(d) for d in data}
            mod.RELEASED_FIXED = {**mod.RELEASED_FIXED, ".gitattributes": frozenset(
                {*mod.RELEASED_FIXED[".gitattributes"], *ids})}
        return inject


class PrePush(PushCase):
    """P1: what leaves the machine, through git's own hooks."""

    @budget(5, "a commit the post-commit hook tries to push, a push refused by the pre-push "
               "hook, a branch pushed and deleted, two in-process checks")
    def test_what_leaves_the_machine(self):
        remote = self.remote_head()
        with self.subTest("a plaintext blob: the post-commit hook prints the refusal and "
                          "never rebases"):
            self.put("projects/leak.md", page("Leak"))
            self.past_the_filter("projects/leak.md")
            r = self.git("commit", "-q", "--no-verify", "-m", "projects: 1 file")
            self.assertRegex(r.stderr, r"(?m)^brain-gate:.*projects/leak\.md")
            self.assertIn("brain: not pushed — the pre-push check refused it", r.stderr)
            self.assertNotIn("rebase", self.git("reflog").stdout)
            self.assertEqual(self.remote_head(), remote)
        self.git("reset", "-q", "--hard", remote)
        with self.subTest("a free-text message past the commit-msg hook"):
            msg = self.sb.root / "msg"
            msg.write_text("notes about the day\n", encoding="utf-8")
            self.git("commit", "-q", "--no-verify", "--allow-empty", "-F", str(msg))
            r = self.git("push", "origin", "main", check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertRegex(r.stderr, r"(?m)^brain-gate:.*not generated")
            self.assertEqual(self.remote_head(), remote)
        self.git("reset", "-q", "--hard", remote)
        with self.subTest("a branch deletion is allowed"):
            self.git("push", "-q", "origin", "main:side")
            r = self.git("push", "origin", "--delete", "side", check=False)
            self.assertEqual(r.returncode, 0, r.stderr)
        with self.subTest("an older released .gitattributes passes, another is refused"):
            sha = self.plumb({".gitattributes": OLDER_GITATTRIBUTES}, "refs/heads/side")
            line = f"refs/heads/side {sha} refs/heads/side {ZERO}\n"

            def pre_push(setup):
                return self.sb.brain("check", "--pre-push", "origin", str(self.remote),
                                     input_text=line, extra=self.env, cwd=self.store, setup=setup)
            r = pre_push(self.released(OLDER_GITATTRIBUTES))
            self.assertEqual(r.returncode, 0, r.stderr)
            r = pre_push(self.released(b"* -filter\n"))
            self.assertEqual(r.returncode, 1)
            self.assertIn(f"brain-gate: {sha} .gitattributes: not a released form of this fixed "
                          f"file", r.stderr)


class Deep(PushCase):
    """`encrypt --status --deep`: P1 over every ref, naming the ref."""

    def deep(self, setup=None):
        return self.sb.brain("encrypt", "--status", "--deep", extra=self.env, cwd=self.store,
                             setup=setup)

    @budget(3, "three `--deep` runs, each decrypting every blob of every ref")
    def test_each_finding_names_its_ref(self):
        self.put("projects/p1.md", page("P1"))
        self.git("add", "projects/p1.md")
        self.git("stash", "-q")
        with self.subTest("a clean store with a stash passes"):
            r = self.deep()
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.plumb({"projects/leak.md": b"plain\n"}, "refs/heads/leak")
        # what a textconv cache keeps: decrypted text in a notes ref
        note = self.sb.root / "note"
        note.write_text("a sentence from a page\n", encoding="utf-8")
        self.git("notes", "--ref", "textconv/git-crypt", "add", "-F", str(note), "HEAD")
        self.plumb({".gitattributes": OLDER_GITATTRIBUTES}, "refs/heads/side")
        r = self.deep(setup=self.released(OLDER_GITATTRIBUTES))
        self.assertEqual(r.returncode, 1)
        with self.subTest("plaintext on a branch names the branch"):
            self.assertRegex(r.stderr, r"(?m)^brain-gate: refs/heads/leak: \S+ "
                                       r"projects/leak\.md: not ciphertext")
        with self.subTest("plaintext under refs/notes names that ref"):
            self.assertRegex(r.stderr, r"(?m)^brain-gate: refs/notes/textconv/git-crypt: .*not "
                                       r"ciphertext")
        with self.subTest("an older released .gitattributes on a branch passes"):
            self.assertNotIn("refs/heads/side", r.stderr)
        with self.subTest("an unreleased .gitattributes on a branch is named"):
            r = self.deep()
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stderr, r"(?m)^brain-gate: refs/heads/side: .*\.gitattributes: "
                                       r"not a released form of this fixed file")


if __name__ == "__main__":
    unittest.main()
