"""Slow tier: the encryption gate rule by rule on a real store (G2–G7 in
`check --staged`, G6 in the commit-msg hook), P1 at push time (the pre-push
hook, and the post-commit hook that pushes), and `encrypt --status --deep`.
Each test stages one bypass the lab found and asserts the rule's message, and
that a refused commit changed nothing."""

from __future__ import annotations

import unittest

from fixture import budget
from test_slow_encryption import DAY, HEADER, StoreCase, page

ZERO = "0" * 40
OLDER_GITATTRIBUTES = b"* filter=git-crypt diff=git-crypt\n"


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

    def committed_page(self) -> str:
        """A page HEAD holds (the template's PERSONAL.md): no commit needed."""
        return "PERSONAL.md"


class Plaintext(GateCase):
    """G2: every staged file but the three fixed ones is ciphertext, and a
    regular file."""

    def test_a_filter_overridden_at_add(self):
        self.put("projects/p1.md", page("P1"))
        self.git("-c", "filter.git-crypt.clean=cat", "-c", "filter.git-crypt.required=false",
                 "add", "projects/p1.md")
        self.refused("projects/p1.md: staged in plaintext")

    def test_hash_object_without_filters_then_update_index(self):
        self.stage_raw("projects/p2.md", b"plain\n")
        self.refused("projects/p2.md: staged in plaintext")

    def test_a_symlink(self):
        (self.store / "projects" / "link.md").symlink_to("../PERSONAL.md")
        self.git("add", "projects/link.md")
        self.refused("projects/link.md: not a regular file (symlinks and submodules")

    def test_a_gitlink(self):
        head = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{head},vendor")
        self.refused("vendor: not a regular file (symlinks and submodules")

    def test_a_nested_gitattributes_is_refused_twice(self):
        """The file switches the filter off below it (G2 sees plaintext) and is
        an attribute source of its own (G5)."""
        self.put("raw/.gitattributes", "* !filter !diff\n")
        self.put("raw/2026-12-09-a.md", "doc\n")
        self.git("add", "raw/2026-12-09-a.md")
        self.refused("raw/2026-12-09-a.md: staged in plaintext",
                     "raw/.gitattributes: an attribute file besides the root .gitattributes "
                     "(in the working tree)")

    def test_info_attributes_is_refused_twice(self):
        info = self.store / ".git" / "info" / "attributes"
        info.parent.mkdir(exist_ok=True)
        info.write_text("raw/** !filter !diff\n", encoding="utf-8")
        self.put("raw/2026-12-09-a.md", "doc\n")
        self.git("add", "raw/2026-12-09-a.md")
        self.refused("raw/2026-12-09-a.md: staged in plaintext",
                     "info/attributes holds an attribute line")

    @budget(3, "a commit past the gate, then one refused by it (about 1 s a commit)")
    def test_a_no_verify_plaintext_commit_blocks_the_next_commit(self):
        self.put("projects/leak.md", page("Leak"))
        self.git("-c", "filter.git-crypt.clean=cat", "-c", "filter.git-crypt.required=false",
                 "add", "projects/leak.md")
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify", "-m",
                 "projects: 1 file")
        head = self.git("rev-parse", "HEAD").stdout
        self.ok("new", "project", "p9", "--status", "active")
        r = self.b("commit", "projects/p9.md")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("projects/leak.md: staged in plaintext", r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)


class Decrypts(GateCase):
    """G3: each changed entry decrypts, to something that is not ciphertext."""

    def test_ciphertext_with_plaintext_appended(self):
        """What an edit in a locked checkout stages: the header is still there."""
        self.stage_raw("PERSONAL.md", self.blob("HEAD:PERSONAL.md") + b"appended\n")
        self.refused("PERSONAL.md: does not decrypt")

    def test_a_working_file_encrypted_twice(self):
        (self.store / "PERSONAL.md").write_bytes(self.blob("HEAD:PERSONAL.md"))
        self.git("add", "PERSONAL.md")
        self.refused("PERSONAL.md: encrypted twice")


class AttributeSources(GateCase):
    """G5: no attribute source but the root `.gitattributes` and git-crypt's."""

    def staged(self):
        self.put("raw/2026-12-09-a.md", "doc\n")
        self.git("add", "raw/2026-12-09-a.md")

    def test_a_nested_gitattributes_in_the_index(self):
        self.stage_raw("resources/.gitattributes", b"# nothing\n")
        self.refused("resources/.gitattributes: an attribute file besides the root "
                     ".gitattributes (in the index)")

    def test_info_attributes_with_comments_only_passes(self):
        info = self.store / ".git" / "info" / "attributes"
        info.parent.mkdir(exist_ok=True)
        info.write_text("# comments only\n\n", encoding="utf-8")
        self.staged()
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_attr_tree(self):
        tree = self.git("rev-parse", "HEAD^{tree}").stdout.strip()
        self.git("config", "attr.tree", tree)
        self.staged()
        self.refused(f"attr.tree is set ({tree})")

    def test_git_attr_source(self):
        self.staged()
        self.refused("GIT_ATTR_SOURCE is set", extra={"GIT_ATTR_SOURCE": "HEAD"})

    def test_core_attributes_file_cannot_switch_the_filter_off(self):
        """Not refused: the root `.gitattributes` outranks it, and the staged
        blob is still ciphertext (lab-v5 8)."""
        attrs = self.sb.root / "attrs"
        attrs.write_text("* !filter !diff\n", encoding="utf-8")
        self.git("config", "core.attributesFile", str(attrs))
        self.staged()
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.blob(":raw/2026-12-09-a.md").startswith(HEADER))


class Messages(GateCase):
    """G6 in the commit-msg hook: a merge commit's message is not generated."""

    @budget(3, "two commits through the hooks, then a merge the commit-msg hook refuses")
    def test_a_merge_commit_is_refused(self):
        self.git("checkout", "-q", "-b", "side")
        self.git("commit", "-q", "--allow-empty", "-m", "projects: 1 file")
        self.git("checkout", "-q", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "goals: 1 file")
        head = self.git("rev-parse", "HEAD").stdout
        r = self.git("merge", "--no-ff", "--no-edit", "side", check=False)
        self.assertG6Refused(r)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)


class Markers(GateCase):
    """G7 reads the added lines of text pages, as git numbers them, and the
    added-lines reader fails closed."""

    def test_a_committed_page_whose_name_git_quotes_is_checked(self):
        """A non-ASCII name, which git C-quotes in a line listing: G7 must
        still read the page (it once checked nothing for it)."""
        rel = "projects/\u00e9t\u00e9.md"
        self.put(rel, page("Summer"))
        self.git("add", rel)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify", "-m",
                 "projects: 1 file")
        p = self.store / rel
        p.write_text(p.read_text(encoding="utf-8") + "<<<<<<< ours\nmine\n=======\ntheirs\n"
                     ">>>>>>> theirs\n", encoding="utf-8")
        self.git("add", rel)
        self.refused(f"{rel}: unresolved conflict markers")

    def test_brain_check_reports_a_whole_page(self):
        self.put("projects/p1.md", page("P1", "text\n>>>>>>> theirs\n"))
        r = self.b("check")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("projects/p1.md: unresolved conflict markers", r.stderr)

    def test_a_textconv_that_fails_is_an_error_not_no_lines(self):
        fail = self.sb.root / "fail-textconv"
        fail.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        fail.chmod(0o755)
        self.git("config", "diff.git-crypt.textconv", f"{fail} diff")
        page_ = self.store / self.committed_page()
        page_.write_text(page_.read_text(encoding="utf-8") + "<<<<<<< ours\n", encoding="utf-8")
        self.git("add", self.committed_page())
        self.refused(f"cannot read the staged diff of {self.committed_page()}")

    def test_a_binary_capture_passes_with_text_hunks(self):
        """textconv decrypts it, so git shows `+` lines, never `Binary files`;
        G7 and the state lint read `*.md` only."""
        (self.store / "raw" / "2026-12-09-scan.bin").write_bytes(b"\x00\x01scan\xff\n<<<<<<< x\n")
        self.git("add", "raw/2026-12-09-scan.bin")
        diff = self.sb.run([self.git_bin, "-C", self.store, "diff", "--cached", "--textconv",
                            "--", "raw/2026-12-09-scan.bin"], text=False, check=True).stdout
        self.assertNotIn(b"Binary files", diff)
        self.assertIn(b"\n+<<<<<<< x", diff)
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stderr)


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

    def pre_push(self, ref: str, sha: str, setup=None):
        line = f"{ref} {sha} {ref} {ZERO}\n"
        return self.sb.brain("check", "--pre-push", "origin", str(self.remote), input_text=line,
                             extra=self.env, cwd=self.store, setup=setup)

    def released(self, *data: bytes):
        """A setup that adds `data`'s blob ids to `.gitattributes`'s released set."""
        def inject(mod):
            ids = {mod._git_blob_id(d) for d in data}
            mod.RELEASED_FIXED = {**mod.RELEASED_FIXED, ".gitattributes": frozenset(
                {*mod.RELEASED_FIXED[".gitattributes"], *ids})}
        return inject


class PrePush(PushCase):
    """P1: what leaves the machine."""

    def test_a_branch_deletion_is_allowed(self):
        self.git("push", "-q", "origin", "main:side")
        r = self.git("push", "origin", "--delete", "side", check=False)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_locked_clone_pushes_nothing(self):
        clone = self.sb.root / "lk"
        self.sb.run([self.git_bin, "clone", "-q", self.remote, clone], check=True)
        self.ok("hooks", "--install", store=clone)
        self.git("-c", "core.hooksPath=/dev/null", "-c", "user.email=t@example.invalid",
                 "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "projects: 1 file",
                 store=clone)
        r = self.git("push", "origin", "main", store=clone, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.stderr, r"(?m)^brain-gate: store is locked")
        self.assertNotEqual(self.remote_head(), self.git("rev-parse", "HEAD", store=clone).stdout)

    def test_a_push_after_the_remote_moved_is_rejected_by_git(self):
        other = self.sb.root / "other"
        self.sb.run([self.git_bin, "clone", "-q", self.remote, other], check=True)
        self.git("-c", "user.email=o@example.invalid", "-c", "user.name=o", "commit", "-q",
                 "--allow-empty", "-m", "goals: 1 file", store=other)
        self.git("push", "-q", "origin", "main", store=other)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m",
                 "projects: 1 file")
        r = self.git("push", "origin", "main", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("brain-gate:", r.stderr)     # the hook ran and passed
        self.assertIn("rejected", r.stderr)

    def test_an_older_released_gitattributes_passes_and_another_is_refused(self):
        sha = self.plumb({".gitattributes": OLDER_GITATTRIBUTES}, "refs/heads/side")
        r = self.pre_push("refs/heads/side", sha, setup=self.released(OLDER_GITATTRIBUTES))
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.pre_push("refs/heads/side", sha, setup=self.released(b"* -filter\n"))
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"brain-gate: {sha} .gitattributes: not a released form of this fixed "
                      f"file", r.stderr)

    @budget(2.5, "a commit that the post-commit hook tries to push")
    def test_the_post_commit_hook_prints_the_refusal_and_never_rebases(self):
        self.put("projects/leak.md", page("Leak"))
        self.git("-c", "filter.git-crypt.clean=cat", "-c", "filter.git-crypt.required=false",
                 "add", "projects/leak.md")
        remote = self.remote_head()
        r = self.git("commit", "-q", "--no-verify", "-m", "projects: 1 file")
        self.assertRegex(r.stderr, r"(?m)^brain-gate:.*projects/leak\.md")
        self.assertIn("brain: not pushed — the pre-push check refused it", r.stderr)
        self.assertNotIn("rebase", self.git("reflog").stdout)
        self.assertEqual(self.remote_head(), remote)


class Deep(PushCase):
    """`encrypt --status --deep`: P1 over every ref, naming the ref."""

    def deep(self, setup=None):
        return self.sb.brain("encrypt", "--status", "--deep", extra=self.env, cwd=self.store,
                             setup=setup)

    def test_a_clean_store_passes(self):
        r = self.deep()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_plaintext_on_a_branch_names_the_branch(self):
        self.plumb({"projects/leak.md": b"plain\n"}, "refs/heads/leak")
        r = self.deep()
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"(?m)^brain-gate: refs/heads/leak: \S+ projects/leak\.md: "
                                   r"not ciphertext")

    def test_plaintext_under_refs_notes_names_that_ref(self):
        """What a textconv cache keeps: decrypted text in a notes ref."""
        note = self.sb.root / "note"
        note.write_text("a sentence from a page\n", encoding="utf-8")
        self.git("notes", "--ref", "textconv/git-crypt", "add", "-F", str(note), "HEAD")
        r = self.deep()
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"(?m)^brain-gate: refs/notes/textconv/git-crypt: .*not "
                                   r"ciphertext")

    @budget(1.5, "two `--deep` runs, each decrypting every blob of every ref")
    def test_an_older_released_gitattributes_on_a_branch(self):
        self.plumb({".gitattributes": OLDER_GITATTRIBUTES}, "refs/heads/side")
        r = self.deep(setup=self.released(OLDER_GITATTRIBUTES))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.deep()
        self.assertEqual(r.returncode, 1)
        self.assertIn("refs/heads/side", r.stderr)
        self.assertIn(".gitattributes: not a released form of this fixed file", r.stderr)


if __name__ == "__main__":
    unittest.main()
