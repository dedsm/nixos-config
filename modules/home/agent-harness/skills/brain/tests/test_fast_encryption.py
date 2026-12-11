"""Fast tier: the encryption package's rules that need no git — the real-store
guard, the added-lines reader failing closed, the `brain encrypt` modes, G6's
message test, the fixed `.gitattributes`, and the removed message forms."""

from __future__ import annotations

import unittest
from unittest import mock

from fixture import BRAIN_PY, TEMPLATES, SandboxCase, load_brain


class RealStoreGuard(SandboxCase):
    """With no BRAIN_DIR, a command that writes or caches is refused when
    BRAIN_TEST is set or this is not the installed CLI, naming the store and
    the variable that lifts the refusal."""

    def brain(self, *args, **extra):
        return self.sb.brain(*args, unset=("BRAIN_DIR",), extra=extra)

    def test_a_writer_is_refused_under_brain_test(self):
        r = self.brain("new", "project", "x", BRAIN_TEST="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"refusing `new` on the default store {self.sb.home / 'brain'}", r.stderr)
        self.assertIn("neither --store nor BRAIN_DIR is set and BRAIN_TEST is set", r.stderr)
        self.assertIn("BRAIN_ALLOW_REAL_STORE=1", r.stderr)
        self.assertFalse((self.sb.home / "brain").exists())

    def test_a_checkout_cli_is_refused_without_brain_test(self):
        for args in (("log", "an entry"), ("commit",), ("day",), ("health",), ("sync",),
                     ("version", "--stamp"), ("hooks", "--install"), ("encrypt", "--unlock")):
            with self.subTest(args=args):
                r = self.brain(*args)
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertIn("this CLI is not the installed one", r.stderr)

    def test_read_only_commands_are_not_refused(self):
        for args in (("version",), ("today",), ("encrypt", "--status"), ("hooks", "--check")):
            with self.subTest(args=args):
                r = self.brain(*args, BRAIN_TEST="1")
                self.assertNotIn("refusing", r.stderr)

    def test_the_variable_lifts_it(self):
        r = self.brain("new", "project", "x", BRAIN_TEST="1", BRAIN_ALLOW_REAL_STORE="1")
        self.assertNotIn("refusing `new`", r.stderr)

    def test_an_explicit_directory_is_not_the_default_store(self):
        r = self.brain("init", str(self.sb.root / "elsewhere"), "--no-gpg", BRAIN_TEST="1")
        self.assertNotIn("refusing", r.stderr)


class AddedLines(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()
        self.b._has_head = lambda: True
        # HEAD has the page: its added lines come from the diff
        self.b._head_entries = lambda paths: {p: "0" * 40 for p in paths}

    def run_with(self, result):
        with mock.patch.object(self.b, "_run", return_value=result):
            return self.b._staged_added_lines("projects/p1.md")

    def test_a_binary_line_is_an_error_not_no_lines(self):
        ok = self.b.RunResult("ok", "diff --git a/p b/p\nBinary files a/p and b/p differ\n", "")
        with self.assertRaises(self.b.StagedTreeError) as cm:
            self.run_with(ok)
        self.assertIn("as binary (the git-crypt textconv did not run)", str(cm.exception))

    def test_a_failing_diff_is_an_error_naming_git(self):
        bad = self.b.RunResult("unavailable", "", "fatal: simulated", 128, "fatal: simulated\n")
        with self.assertRaises(self.b.StagedTreeError) as cm:
            self.run_with(bad)
        self.assertIn("cannot read the staged diff of projects/p1.md", str(cm.exception))
        self.assertIn("simulated", str(cm.exception))

    def test_hunks_are_read(self):
        ok = self.b.RunResult("ok", "@@ -3,0 +4,2 @@\n+a\n+b\n@@ -9 +11 @@\n-x\n+y\n", "")
        self.assertEqual(self.run_with(ok), {4, 5, 11})

    def test_only_text_pages(self):
        with self.assertRaises(ValueError):
            self.b._staged_added_lines("raw/x.pdf")


class EncryptModes(SandboxCase):
    def test_exactly_one_mode(self):
        for args in ((), ("--status", "--lock"), ("--unlock", "--repoint")):
            with self.subTest(args=args):
                r = self.sb.brain("encrypt", *args)
                self.assertEqual(r.returncode, 2, r.stderr)

    def test_modifiers_belong_to_their_mode(self):
        for args, msg in ((("--lock", "--deep"), "--deep and --json go with --status"),
                          (("--status", "--key-file", "k"), "--key-file goes with --unlock")):
            with self.subTest(args=args):
                r = self.sb.brain("encrypt", *args)
                self.assertEqual(r.returncode, 1)
                self.assertIn(msg, r.stderr)

    def test_init_takes_one_key_source(self):
        r = self.sb.brain("init", str(self.sb.root / "x"), "--no-gpg", "--gpg-key", "k")
        self.assertEqual(r.returncode, 2)


class PinentryCanAsk(unittest.TestCase):
    """A locked store unlocks by itself only where gpg's pinentry can reach the
    person; under BRAIN_TEST only BRAIN_TEST_PINENTRY says so."""

    def test_a_terminal_or_a_display(self):
        b = load_brain()
        cases = (({}, False, "linux", False),
                 ({"WAYLAND_DISPLAY": "wayland-1"}, False, "linux", True),
                 ({"DISPLAY": ":0"}, False, "linux", True), ({}, True, "linux", True),
                 ({}, False, "darwin", True),
                 ({"SSH_CONNECTION": "a b c d"}, False, "darwin", False),
                 ({"SSH_TTY": "/dev/pts/1", "DISPLAY": ":10"}, False, "linux", False),
                 ({"SSH_CONNECTION": "a b c d"}, True, "linux", True),
                 ({"BRAIN_TEST": "1", "DISPLAY": ":0"}, True, "linux", False),
                 ({"BRAIN_TEST": "1", "BRAIN_TEST_PINENTRY": "1"}, False, "linux", True))
        for env, tty, platform, want in cases:
            with self.subTest(env=env, tty=tty, platform=platform):
                stdin = mock.Mock()
                stdin.isatty.return_value = tty
                with mock.patch.dict("os.environ", env, clear=True), \
                        mock.patch.object(b.sys, "stdin", stdin), \
                        mock.patch.object(b.sys, "platform", platform):
                    self.assertIs(b._pinentry_can_ask(), want)


# Functions of brain.py that may read a file directly (not through
# `_read_store`), and why: none of them reads a page.
DIRECT_READS = {
    "_read_store": "the one store reader: refuses ciphertext (StoreLocked)",
    "_attribute_sources": "info/attributes, in the git directory (G5)",
    "_check_commit_msg": "the commit message file git hands the commit-msg hook",
    "_fixed_gitignore": "the template's .gitignore",
    "_ciphertext_files": "the first ten bytes, to find ciphertext",
    "_stale_plaintext": "the first ten bytes, to skip ciphertext",
    "_stamp_is_ciphertext": "the stamp's first ten bytes, to find ciphertext",
    "_cache_read": "the activity cache, in the git directory",
    "_quick_key": "git's HEAD file, to tell whether HEAD moved",
    "_encryption_findings": "the two fixed files, plaintext by design",
    "_notify_read": "the notify state, outside the store",
    "_notify_locked": "the notify lock file, outside the store",
    "_hooks_problems": "the hook shims, in the git directory",
    "_install_hooks": "the hook shims, in the git directory",
    "cmd_init": "the template's .gitignore",
    "_resmudge": "a ciphertext working file, decrypted, never parsed",
    "_encrypt_unlock": "key files",
    "_open_unlock_lock": "the unlock lock file, in the git directory",
    "_encrypt_verify_key": "the local key file",
    "cmd_sync": "the fixed files, the manual's bytes, the template, info/exclude",
    "_gen_snapshot": "the generated files' working bytes, kept to put them back (never parsed)",
    "_rollback": "the pre-image of a write set, written back as bytes (never parsed)",
    "_write_plan": "the pre-images of a write set, kept to put them back (never parsed)",
    "cmd_edit": "the page's bytes before and after the editor ran, to tell whether it changed",
}


class StoreReads(unittest.TestCase):
    """Every page read goes through `_read_store`, so a ciphertext working file
    is an error and never parsed as text; no checkout of the index to disk."""

    def test_direct_reads_only_where_allowed(self):
        import ast  # noqa: PLC0415
        found = {}

        class V(ast.NodeVisitor):
            stack = ["<module>"]

            def visit_FunctionDef(self, n):
                self.stack.append(n.name)
                self.generic_visit(n)
                self.stack.pop()

            def visit_Call(self, n):
                f = n.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                if name in ("read_text", "read_bytes", "open"):
                    found.setdefault(self.stack[-1], []).append(n.lineno)
                self.generic_visit(n)
        V().visit(ast.parse(BRAIN_PY.read_text(encoding="utf-8")))
        self.assertEqual(sorted(set(found) - set(DIRECT_READS)), [])
        self.assertEqual(sorted(set(DIRECT_READS) - set(found)), [], "stale allow-list entry")

    def test_no_checkout_of_the_index_and_no_check_attr(self):
        src = BRAIN_PY.read_text(encoding="utf-8")
        self.assertNotIn('"checkout-index"', src)
        self.assertNotIn('"check-attr"', src)


class Constants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_the_fixed_gitattributes(self):
        lines = self.b.GITATTRIBUTES.splitlines()
        self.assertEqual(len(lines), 5)
        self.assertEqual(lines[1], "* filter=git-crypt diff=git-crypt")
        self.assertEqual(self.b._git_blob_id(self.b.GITATTRIBUTES.encode()),
                         "2ddd4e18f38d018acefb33f3f5ebb00cdffbbb9b")
        self.assertIn(self.b._git_blob_id(self.b.GITATTRIBUTES.encode()),
                      self.b.RELEASED_FIXED[".gitattributes"])

    def test_the_template_gitignore_is_a_released_fixed_file(self):
        """A change to templates/.gitignore must add its blob id to
        RELEASED_FIXED (append-only), or P1 refuses every store's history."""
        data = (TEMPLATES / ".gitignore").read_bytes()
        self.assertIn(self.b._git_blob_id(data), self.b.RELEASED_FIXED[".gitignore"])

    def test_g6_takes_generated_forms_only(self):
        ok = ("projects: 1 file", "log", "brain sync: stamp v20", "store: 3 files\n\n")
        bad = ("notes on project x", "projects: 1 file\n\n# Conflicts:\n#\tlog.md",
               "brain sync: reindex after rebase", "")
        for text in ok:
            with self.subTest(ok=text):
                self.assertTrue(self.b._g6_ok(text))
        for text in bad:
            with self.subTest(bad=text):
                self.assertFalse(self.b._g6_ok(text))

    def test_plaintext_paths(self):
        for p, want in ((".gitattributes", True), (".gitignore", True),
                        (".git-crypt/keys/default/0/X.gpg", True), (".git-crypt/.gitattributes", True),
                        ("raw/.gitattributes", False), ("projects/p.md", False),
                        (".gitignore.bak", False)):
            with self.subTest(path=p):
                self.assertEqual(self.b._is_plaintext_path(p), want)


HEADER = b"\0GITCRYPT\0"
KEY_FILE = ".git-crypt/keys/default/0/" + "A" * 40 + ".gpg"


class MarkerLines(unittest.TestCase):
    """G7 indexes a page's text with git's line numbers, which count `\n` only."""

    def test_a_line_separator_and_a_form_feed_do_not_shift_the_numbers(self):
        b = load_brain()
        # git: line 1 holds U+2028, line 2 a form feed, line 3 is the marker
        text = "one\u2028still one\ntwo\fstill two\n<<<<<<< ours\n"
        self.assertTrue(b._marker_findings("projects/p.md", text, {3}))
        self.assertFalse(b._marker_findings("projects/p.md", text, {1, 2}))

    def test_a_new_pages_added_lines_are_its_git_lines(self):
        b = load_brain()
        b._has_head = lambda: False
        text = "a b\nc\x1cd\n<<<<<<< ours\n"
        b._staged_texts = lambda paths: {p: text for p in paths}
        b._ADDED_CACHE.clear()
        added = b._staged_added_lines("projects/p.md")
        self.assertTrue(b._marker_findings("projects/p.md", text, added))
        self.assertEqual(max(added), len(text.split("\n")))


class StagedNames(unittest.TestCase):
    """The staged name lists are read NUL-separated (`-z`): git C-quotes a
    name with a non-ASCII byte in a line listing (`"projects/\\303\\251.md"`),
    which no longer ends in `.md`, so G7 skipped the page and `brain commit`
    put it in no bucket."""

    def staged(self, out: str):
        b = load_brain()
        calls = []

        def git(*args, **kw):
            calls.append(args)
            return b.RunResult("ok", out, "", 0)
        b._git_store = git
        return b, calls

    def test_a_non_ascii_name_stays_whole(self):
        b, calls = self.staged("M\0projects/\u00e9.md\0A\0raw/a b.md\0")
        self.assertEqual(b._staged_changes(), {"projects/\u00e9.md": "M", "raw/a b.md": "A"})
        self.assertIn("-z", calls[0])

    def test_a_rename_keeps_both_names(self):
        b, calls = self.staged("R100\0projects/old.md\0projects/\u00e9.md\0M\0log.md\0")
        self.assertEqual(b._staged_renames(), {"projects/old.md": "projects/\u00e9.md"})
        self.assertIn("-z", calls[0])

    def test_the_name_only_readers(self):
        b, calls = self.staged("raw/r\u00e9union.md\0raw/inbox/a.md\0")
        self.assertEqual(b._staged_raw_modifications(), ["raw/r\u00e9union.md", "raw/inbox/a.md"])
        self.assertEqual([p.name for p in b._staged_pages()], ["r\u00e9union.md", "a.md"])
        self.assertTrue(all("-z" in c for c in calls), calls)


class FixedFiles(SandboxCase):
    """G4 over an index: the fixed files' current bytes, and `.git-crypt/`
    holding git-crypt's attributes and OpenPGP key files only."""

    def setUp(self):
        super().setUp()
        self.b = load_brain()
        env = mock.patch.dict("os.environ", {"BRAIN_TEMPLATE_DIR": str(TEMPLATES)})
        env.start()
        self.addCleanup(env.stop)
        self.files = {".gitattributes": self.b.GITATTRIBUTES.encode(),
                      ".gitignore": (TEMPLATES / ".gitignore").read_bytes(),
                      ".git-crypt/.gitattributes": self.b.GITCRYPT_ATTRIBUTES,
                      KEY_FILE: b"\x85\x01\x0copenpgp"}

    def problems(self, files, modes=None):
        entries = {p: ((modes or {}).get(p, "100644"), f"{i:040x}")
                   for i, p in enumerate(files)}
        raw = {entries[p][1]: data for p, data in files.items()}
        return self.b._fixed_problems(entries, raw)

    def test_the_fixed_files_and_a_real_key_file_pass(self):
        self.assertEqual(self.problems(self.files), [])

    def test_a_changed_line_in_gitattributes(self):
        files = {**self.files, ".gitattributes": self.files[".gitattributes"] + b"*.md -diff\n"}
        self.assertEqual(self.problems(files), [f".gitattributes: {self.b.G4_FIXED}"])

    def test_an_extra_line_in_gitignore(self):
        files = {**self.files, ".gitignore": self.files[".gitignore"] + b"notes/\n"}
        self.assertEqual(self.problems(files), [f".gitignore: {self.b.G4_FIXED}"])

    def test_a_missing_fixed_file(self):
        files = {k: v for k, v in self.files.items() if k != ".gitignore"}
        self.assertEqual(self.problems(files), [f".gitignore: {self.b.G4_FIXED}"])

    def test_a_stray_file_under_git_crypt(self):
        files = {**self.files, ".git-crypt/notes.txt": b"\x85hello"}
        errs = self.problems(files)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn(".git-crypt/notes.txt: .git-crypt/ holds only", errs[0])

    def test_a_key_file_that_is_not_openpgp(self):
        files = {**self.files, KEY_FILE: b"plaintext key"}
        errs = self.problems(files)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn(f"{KEY_FILE}: not an OpenPGP message", errs[0])

    def test_a_key_file_that_is_a_symlink(self):
        errs = self.problems(self.files, modes={KEY_FILE: "120000"})
        self.assertIn(f"{KEY_FILE}: .git-crypt/ holds only", errs[0])

    def test_git_crypts_attributes_changed(self):
        files = {**self.files, ".git-crypt/.gitattributes": b"* !filter\n"}
        self.assertEqual(self.problems(files),
                         [f".git-crypt/.gitattributes: {self.b.G4_FIXED}"])

    def test_an_older_released_form_is_refused(self):
        """RELEASED_FIXED lets history keep an older form past P1; G4 stages
        today's bytes only."""
        older = b"* filter=git-crypt diff=git-crypt\n"
        self.b.RELEASED_FIXED = {**self.b.RELEASED_FIXED, ".gitattributes": frozenset(
            {*self.b.RELEASED_FIXED[".gitattributes"], self.b._git_blob_id(older)})}
        files = {**self.files, ".gitattributes": older}
        self.assertEqual(self.problems(files), [f".gitattributes: {self.b.G4_FIXED}"])


class BlobFindings(unittest.TestCase):
    """P1 (3) over the blobs of a push range (git's answers stubbed): each is
    ciphertext that decrypts, a released form of a fixed file, or an OpenPGP
    key file; a refusal names the commit that brought the blob."""

    def findings(self, blobs: dict, bad=(), released=None):
        b = load_brain()
        ids = {k: f"{i + 1:040x}" for i, k in enumerate(blobs)}
        b._range_objects = lambda rng: [(ids[k], k[1]) for k in blobs]
        b._raw_blobs = lambda pairs: {ids[k]: data for k, data in blobs.items()}

        def decrypt(oid, path, deadline):
            if any(ids[k] == oid for k in bad):
                raise b.BlobError(f"{path}: does not decrypt")
            return b"text\n"
        b._decrypt = decrypt
        b._introducing_commits = lambda rng: {oid: f"c{oid[1:]}" for oid in ids.values()}
        if released:
            b.RELEASED_FIXED = {**b.RELEASED_FIXED, **released}
        return b, ids, b._blob_findings(["tip", "--not", "--remotes=origin"])

    def test_one_bad_blob_at_a_path_names_only_its_commit(self):
        good, bad = ("g", "projects/p.md"), ("b", "projects/p.md")
        _, ids, out = self.findings({good: HEADER + b"good", bad: HEADER + b"bad"}, bad=[bad])
        self.assertEqual(out, [f"c{ids[bad][1:]} projects/p.md: does not decrypt"])

    def test_each_decrypt_problem_keeps_its_reason(self):
        """An empty file and one encrypted twice are named as such, not as
        "does not decrypt" (G3's three reasons, short)."""
        b = load_brain()
        pairs = {("e", "resources/empty.md"): b.G3_EMPTY, ("t", "projects/t.md"): b.G3_TWICE,
                 ("f", "projects/f.md"): b.G3_FAILS}
        b._range_objects = lambda rng: list(pairs)
        b._raw_blobs = lambda prs: {oid: HEADER for oid, _ in prs}
        b._decrypt_problems = lambda enc: dict(pairs)
        b._introducing_commits = lambda rng: {}
        self.assertEqual(sorted(b._blob_findings(["tip"])),
                         ["tip projects/f.md: does not decrypt",
                          "tip projects/t.md: encrypted twice", "tip resources/empty.md: empty"])

    def test_plaintext_is_refused(self):
        _, ids, out = self.findings({("p", "projects/leak.md"): b"---\ntitle: leak\n"})
        self.assertEqual(out, [f"c{ids[('p', 'projects/leak.md')][1:]} projects/leak.md: "
                               f"not ciphertext"])

    def test_released_fixed_forms_and_key_files_pass(self):
        b = load_brain()
        blobs = {("a", ".gitattributes"): b.GITATTRIBUTES.encode(),
                 ("i", ".gitignore"): (TEMPLATES / ".gitignore").read_bytes(),
                 ("g", ".git-crypt/.gitattributes"): b.GITCRYPT_ATTRIBUTES,
                 ("k", KEY_FILE): b"\x85\x01key"}
        _, ids, out = self.findings(blobs)
        # the stub's blob ids are not the released ones: refused at each fixed path
        self.assertEqual(len(out), 3, out)
        _, ids, out = self.findings(blobs, released={
            p: frozenset({ids[(n, p)]}) for (n, p) in blobs if p != KEY_FILE})
        self.assertEqual(out, [])

    def test_a_second_released_member_passes_and_a_non_member_is_refused(self):
        older, other = ("o", ".gitattributes"), ("x", ".gitattributes")
        blobs = {older: b"* filter=git-crypt diff=git-crypt\n", other: b"* -filter\n"}
        b = load_brain()
        ids = {k: f"{i + 1:040x}" for i, k in enumerate(blobs)}
        _, _, out = self.findings(blobs, released={".gitattributes": frozenset(
            {*b.RELEASED_FIXED[".gitattributes"], ids[older]})})
        self.assertEqual(out, [f"c{ids[other][1:]} .gitattributes: not a released form of this "
                               f"fixed file"])

    def test_a_key_file_that_is_not_openpgp_is_refused(self):
        _, ids, out = self.findings({("k", KEY_FILE): b"plain key"})
        self.assertEqual(out, [f"c{ids[('k', KEY_FILE)][1:]} {KEY_FILE}: not ciphertext"])


class Gitkeep(SandboxCase):
    def test_every_template_gitkeep_holds_the_line(self):
        b = load_brain()
        keeps = sorted(TEMPLATES.rglob(".gitkeep"))
        self.assertTrue(keeps)
        for k in keeps:
            with self.subTest(path=str(k.relative_to(TEMPLATES))):
                self.assertEqual(k.read_text(encoding="utf-8"), b.GITKEEP)

    def test_normalize_fills_an_empty_gitkeep(self):
        """A store moved from an older version brings empty `.gitkeep` files,
        which G3 refuses; the move's `brain normalize` fills them."""
        store = self.sb.root / "s"
        for d in ("projects", "raw", "tmp", ".hidden"):
            (store / d).mkdir(parents=True)
            (store / d / ".gitkeep").write_bytes(b"")
        (store / "raw" / "kept").mkdir()
        (store / "raw" / "kept" / ".gitkeep").write_text("mine\n", encoding="utf-8")
        r = self.sb.brain("normalize", extra={"BRAIN_DIR": str(store), "BRAIN_TODAY": "2026-12-09",
                                              "BRAIN_TEST": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("normalized projects/.gitkeep", r.stdout)
        b = load_brain()
        for d in ("projects", "raw"):
            self.assertEqual((store / d / ".gitkeep").read_text(encoding="utf-8"), b.GITKEEP)
        for d in ("tmp", ".hidden"):                   # scratch and hidden: left alone
            self.assertEqual((store / d / ".gitkeep").read_bytes(), b"")
        self.assertEqual((store / "raw" / "kept" / ".gitkeep").read_text(encoding="utf-8"),
                         "mine\n")


if __name__ == "__main__":
    unittest.main()
