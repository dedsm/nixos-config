"""Fast tier: the encryption package's rules that need no git — the real-store
guard, the added-lines reader failing closed, the `brain encrypt` modes, G6's
message test, the fixed files (G4 and P1's released forms), P1's per-line
decisions, and the staged name lists."""

from __future__ import annotations

import ast
import unittest
from unittest import mock

from fixture import BRAIN_PY, TEMPLATES, SandboxCase, budget, calls_by_function, load_brain


class RealStoreGuard(SandboxCase):
    """With no BRAIN_DIR, a command that writes or caches is refused when
    BRAIN_TEST is set or this is not the installed CLI, naming the store and
    the variable that lifts the refusal."""

    def brain(self, *args, **extra):
        return self.sb.brain(*args, unset=("BRAIN_DIR",), extra=extra)

    def test_writers_on_the_default_store_are_refused(self):
        with self.subTest("a writer under BRAIN_TEST"):
            r = self.brain("new", "project", "x", BRAIN_TEST="1")
            self.assertEqual(r.returncode, 1)
            self.assertIn(f"refusing `new` on the default store {self.sb.home / 'brain'}",
                          r.stderr)
            self.assertIn("neither --store nor BRAIN_DIR is set and BRAIN_TEST is set", r.stderr)
            self.assertIn("BRAIN_ALLOW_REAL_STORE=1", r.stderr)
            self.assertFalse((self.sb.home / "brain").exists())
        for args in (("log", "an entry"), ("commit",), ("day",), ("health",), ("sync",),
                     ("version", "--stamp"), ("hooks", "--install"), ("encrypt", "--unlock")):
            with self.subTest("a checkout CLI without BRAIN_TEST", args=args):
                r = self.brain(*args)
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertIn("this CLI is not the installed one", r.stderr)

    def test_what_is_not_refused(self):
        cases = [(f"read-only: {' '.join(a)}", a, {}) for a in
                 (("version",), ("today",), ("encrypt", "--status"), ("hooks", "--check"))]
        cases += [("BRAIN_ALLOW_REAL_STORE lifts it", ("new", "project", "x"),
                   {"BRAIN_ALLOW_REAL_STORE": "1"}),
                  ("an explicit directory is not the default store",
                   ("init", str(self.sb.root / "elsewhere"), "--no-gpg"), {})]
        for why, args, extra in cases:
            with self.subTest(why):
                r = self.brain(*args, BRAIN_TEST="1", **extra)
                self.assertNotIn("refusing", r.stderr)


class AddedLines(SandboxCase):
    """G7's added-lines reader fails closed: an unreadable diff is never "no
    lines"."""

    def test_the_staged_diff_of_a_head_page(self):
        b = load_brain()
        b._has_head = lambda: True
        # HEAD has the page: its added lines come from the diff
        b._head_entries = lambda paths: {p: "0" * 40 for p in paths}
        cases = (
            ("a binary line is an error", b.RunResult(
                "ok", "diff --git a/p b/p\nBinary files a/p and b/p differ\n", ""),
             ("as binary (the git-crypt textconv did not run)",)),
            ("a failing diff is an error naming git", b.RunResult(
                "unavailable", "", "fatal: simulated", 128, "fatal: simulated\n"),
             ("cannot read the staged diff of projects/p1.md", "simulated")),
            ("hunks are read", b.RunResult(
                "ok", "@@ -3,0 +4,2 @@\n+a\n+b\n@@ -9 +11 @@\n-x\n+y\n", ""), {4, 5, 11}),
        )
        for why, result, want in cases:
            with self.subTest(why):
                b._ADDED_CACHE.clear()
                with mock.patch.object(b, "_run", return_value=result):
                    if isinstance(want, set):
                        self.assertEqual(b._staged_added_lines("projects/p1.md"), want)
                        continue
                    with self.assertRaises(b.StagedTreeError) as cm:
                        b._staged_added_lines("projects/p1.md")
                for text in want:
                    self.assertIn(text, str(cm.exception))
        with self.subTest("text pages only"), self.assertRaises(ValueError):
            b._staged_added_lines("raw/x.pdf")

    def test_git_line_numbers(self):
        """G7 indexes a page's text with git's line numbers, which count `\n`
        only; a new page's added lines are all its git lines."""
        b = load_brain()
        with self.subTest("a line separator and a form feed do not shift the numbers"):
            # git: line 1 holds U+2028, line 2 a form feed, line 3 is the marker
            text = "one still one\ntwo\fstill two\n<<<<<<< ours\n"
            self.assertTrue(b._marker_findings("projects/p.md", text, {3}))
            self.assertFalse(b._marker_findings("projects/p.md", text, {1, 2}))
        with self.subTest("a new page's added lines are its git lines"):
            b._has_head = lambda: False
            text = "a b\nc\x1cd\n<<<<<<< ours\n"
            b._staged_texts = lambda paths: {p: text for p in paths}
            b._ADDED_CACHE.clear()
            added = b._staged_added_lines("projects/p.md")
            self.assertTrue(b._marker_findings("projects/p.md", text, added))
            self.assertEqual(max(added), len(text.split("\n")))


class EncryptModes(SandboxCase):
    def test_argument_refusals(self):
        for args in (("encrypt",), ("encrypt", "--status", "--lock"),
                     ("encrypt", "--unlock", "--repoint"),
                     ("init", str(self.sb.root / "x"), "--no-gpg", "--gpg-key", "k")):
            with self.subTest("exactly one mode or key source", args=args):
                r = self.sb.brain(*args)
                self.assertEqual(r.returncode, 2, r.stderr)
        for args, msg in ((("--lock", "--deep"), "--deep and --json go with --status"),
                          (("--status", "--key-file", "k"), "--key-file goes with --unlock")):
            with self.subTest("a modifier belongs to its mode", args=args):
                r = self.sb.brain("encrypt", *args)
                self.assertEqual(r.returncode, 1)
                self.assertIn(msg, r.stderr)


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


def _call_name(node: ast.Call) -> str:
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


class StoreReads(unittest.TestCase):
    """Every page read goes through `_read_store`, so a ciphertext working file
    is an error and never parsed as text; no checkout of the index to disk.
    Reads brain.py's AST once per process (`fixture.calls_by_function`)."""

    @budget(0.6, "parses brain.py's AST, once per process (shared with the other static scans)")
    def test_direct_reads_only_where_allowed(self):
        found = {func for func, _ in calls_by_function(
            BRAIN_PY, lambda n: _call_name(n) in ("read_text", "read_bytes", "open"))}
        with self.subTest("no direct read outside the allow-list"):
            self.assertEqual(sorted(found - set(DIRECT_READS)), [])
        with self.subTest("no stale allow-list entry"):
            self.assertEqual(sorted(set(DIRECT_READS) - found), [], "stale allow-list entry")
        with self.subTest("no checkout of the index and no check-attr"):
            src = BRAIN_PY.read_text(encoding="utf-8")
            self.assertNotIn('"checkout-index"', src)
            self.assertNotIn('"check-attr"', src)


HEADER = b"\0GITCRYPT\0"
KEY_FILE = ".git-crypt/keys/default/0/" + "A" * 40 + ".gpg"
OLDER_GITATTRIBUTES = b"* filter=git-crypt diff=git-crypt\n"


class Constants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_todays_fixed_files_are_released_forms(self):
        """A change to a fixed file must add its blob id to RELEASED_FIXED
        (append-only), or P1 refuses every store's history."""
        with self.subTest("the fixed .gitattributes"):
            lines = self.b.GITATTRIBUTES.splitlines()
            self.assertEqual(len(lines), 5)
            self.assertEqual(lines[1], "* filter=git-crypt diff=git-crypt")
            self.assertEqual(self.b._git_blob_id(self.b.GITATTRIBUTES.encode()),
                             "2ddd4e18f38d018acefb33f3f5ebb00cdffbbb9b")
            self.assertIn(self.b._git_blob_id(self.b.GITATTRIBUTES.encode()),
                          self.b.RELEASED_FIXED[".gitattributes"])
        with self.subTest("the template .gitignore"):
            data = (TEMPLATES / ".gitignore").read_bytes()
            self.assertIn(self.b._git_blob_id(data), self.b.RELEASED_FIXED[".gitignore"])

    def test_g6_judges_the_message_as_git_stores_it(self):
        """Trailing blank lines are dropped, comment lines are kept (git may
        store them); the forms themselves are test_fast_commit_msg's."""
        for text, want in (("store: 3 files\n\n", True), ("projects: 1 file", True),
                           ("projects: 1 file\n\n# Conflicts:\n#\tlog.md", False),
                           ("brain sync: reindex after rebase", False)):
            with self.subTest(text=text):
                self.assertIs(self.b._g6_ok(text), want)

    def test_plaintext_paths(self):
        for p, want in ((".gitattributes", True), (".gitignore", True),
                        (".git-crypt/keys/default/0/X.gpg", True), (".git-crypt/.gitattributes", True),
                        ("raw/.gitattributes", False), ("projects/p.md", False),
                        (".gitignore.bak", False)):
            with self.subTest(path=p):
                self.assertEqual(self.b._is_plaintext_path(p), want)


class StagedNames(unittest.TestCase):
    """The staged name lists are read NUL-separated (`-z`): git C-quotes a
    name with a non-ASCII byte in a line listing (`"projects/\\303\\251.md"`),
    which no longer ends in `.md`, so G7 skipped the page and `brain commit`
    put it in no bucket."""

    def test_names_stay_whole(self):
        cases = (
            ("a non-ASCII name stays whole", "M\0projects/é.md\0A\0raw/a b.md\0",
             lambda b: b._staged_changes(), {"projects/é.md": "M", "raw/a b.md": "A"}),
            ("a rename keeps both names", "R100\0projects/old.md\0projects/é.md\0M\0log.md\0",
             lambda b: b._staged_renames(), {"projects/old.md": "projects/é.md"}),
            ("the raw/ modifications", "raw/réunion.md\0raw/inbox/a.md\0",
             lambda b: b._staged_raw_modifications(), ["raw/réunion.md", "raw/inbox/a.md"]),
            ("the staged pages", "raw/réunion.md\0raw/inbox/a.md\0",
             lambda b: [p.name for p in b._staged_pages()], ["réunion.md", "a.md"]),
        )
        for why, out, call, want in cases:
            with self.subTest(why):
                b = load_brain()
                calls = []

                def git(*args, _b=b, _out=out, **kw):
                    calls.append(args)
                    return _b.RunResult("ok", _out, "", 0)
                b._git_store = git
                self.assertEqual(call(b), want)
                self.assertTrue(calls and all("-z" in c for c in calls), calls)


class FixedFiles(SandboxCase):
    """G4 over an index: the fixed files' current bytes, and `.git-crypt/`
    holding git-crypt's attributes and OpenPGP key files only."""

    def test_g4(self):
        b = load_brain()
        env = mock.patch.dict("os.environ", {"BRAIN_TEMPLATE_DIR": str(TEMPLATES)})
        env.start()
        self.addCleanup(env.stop)
        good = {".gitattributes": b.GITATTRIBUTES.encode(),
                ".gitignore": (TEMPLATES / ".gitignore").read_bytes(),
                ".git-crypt/.gitattributes": b.GITCRYPT_ATTRIBUTES,
                KEY_FILE: b"\x85\x01\x0copenpgp"}
        # RELEASED_FIXED lets history keep an older form past P1; G4 stages today's only
        b.RELEASED_FIXED = {**b.RELEASED_FIXED, ".gitattributes": frozenset(
            {*b.RELEASED_FIXED[".gitattributes"], b._git_blob_id(OLDER_GITATTRIBUTES)})}
        fixed = b.G4_FIXED
        cases = (
            ("the fixed files and a real key file pass", {}, {}, []),
            ("a changed line in .gitattributes",
             {".gitattributes": good[".gitattributes"] + b"*.md -diff\n"}, {},
             [f".gitattributes: {fixed}"]),
            ("an extra line in .gitignore", {".gitignore": good[".gitignore"] + b"notes/\n"}, {},
             [f".gitignore: {fixed}"]),
            ("a missing fixed file", {".gitignore": None}, {}, [f".gitignore: {fixed}"]),
            ("a stray file under .git-crypt", {".git-crypt/notes.txt": b"\x85hello"}, {},
             [".git-crypt/notes.txt: .git-crypt/ holds only"]),
            ("a key file that is not OpenPGP", {KEY_FILE: b"plaintext key"}, {},
             [f"{KEY_FILE}: not an OpenPGP message"]),
            ("a key file that is a symlink", {}, {KEY_FILE: "120000"},
             [f"{KEY_FILE}: .git-crypt/ holds only"]),
            ("git-crypt's attributes changed", {".git-crypt/.gitattributes": b"* !filter\n"}, {},
             [f".git-crypt/.gitattributes: {fixed}"]),
            ("an older released form is refused", {".gitattributes": OLDER_GITATTRIBUTES}, {},
             [f".gitattributes: {fixed}"]),
        )
        for why, change, modes, want in cases:
            with self.subTest(why):
                files = {k: v for k, v in {**good, **change}.items() if v is not None}
                entries = {p: (modes.get(p, "100644"), f"{i:040x}") for i, p in enumerate(files)}
                raw = {entries[p][1]: data for p, data in files.items()}
                errs = b._fixed_problems(entries, raw)
                self.assertEqual(len(errs), len(want), errs)
                for err, text in zip(errs, want):
                    self.assertIn(text, err)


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
            b.RELEASED_FIXED = {**b.RELEASED_FIXED, **released(b, ids)}
        return [ln.replace("c" + ids[k][1:], f"<{k[0]}>") for ln in
                b._blob_findings(["tip", "--not", "--remotes=origin"]) for k in blobs
                if "c" + ids[k][1:] in ln]

    def test_each_blob_is_judged_and_named_by_its_commit(self):
        gattr = load_brain().GITATTRIBUTES.encode()
        fixed = {("a", ".gitattributes"): gattr,
                 ("i", ".gitignore"): (TEMPLATES / ".gitignore").read_bytes(),
                 ("g", ".git-crypt/.gitattributes"): load_brain().GITCRYPT_ATTRIBUTES,
                 ("k", KEY_FILE): b"\x85\x01key"}
        cases = (
            ("one bad blob at a path names only its commit",
             {("g", "projects/p.md"): HEADER + b"good", ("b", "projects/p.md"): HEADER + b"bad"},
             [("b", "projects/p.md")], None, ["<b> projects/p.md: does not decrypt"]),
            ("plaintext is refused", {("p", "projects/leak.md"): b"---\ntitle: leak\n"}, (), None,
             ["<p> projects/leak.md: not ciphertext"]),
            ("a key file that is not OpenPGP is refused", {("k", KEY_FILE): b"plain key"}, (),
             None, [f"<k> {KEY_FILE}: not ciphertext"]),
            # the stub's blob ids are not the released ones: refused at each fixed path
            ("fixed files whose ids are not released", fixed, (), None,
             ["<a> .gitattributes: not a released form of this fixed file",
              "<i> .gitignore: not a released form of this fixed file",
              "<g> .git-crypt/.gitattributes: not a released form of this fixed file"]),
            ("released fixed forms and key files pass", fixed, (),
             lambda b, ids: {p: frozenset({ids[(n, p)]}) for (n, p) in fixed if p != KEY_FILE},
             []),
            ("a second released member passes and a non-member is refused",
             {("o", ".gitattributes"): OLDER_GITATTRIBUTES, ("x", ".gitattributes"): b"* -filter\n"},
             (), lambda b, ids: {".gitattributes": frozenset(
                 {*b.RELEASED_FIXED[".gitattributes"], ids[("o", ".gitattributes")]})},
             ["<x> .gitattributes: not a released form of this fixed file"]),
        )
        for why, blobs, bad, released, want in cases:
            with self.subTest(why):
                self.assertEqual(sorted(self.findings(blobs, bad, released)), sorted(want))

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


class PrePushLines(unittest.TestCase):
    """P1's decision per pre-push line before any history is read: a deletion
    sends nothing, only branches are pushed, and a locked or plain checkout
    pushes nothing (`_crypt_state` stubbed; the history checks are
    test_slow_crypt_gate.PrePush)."""

    def test_each_line(self):
        zero, sha = "0" * 40, "1" * 40
        cases = (
            ("a branch deletion is allowed", "unlocked",
             [f"(delete) {zero} refs/heads/side {sha}"], []),
            ("a tag is refused", "unlocked", [f"refs/tags/t1 {sha} refs/tags/t1 {zero}"],
             ["brain-gate: refs/tags/t1: only branches are pushed"]),
            ("a malformed line is skipped", "unlocked", ["refs/heads/main"], []),
            ("a locked checkout pushes nothing", "locked",
             [f"refs/heads/main {sha} refs/heads/main {zero}"],
             ["brain-gate: store is locked (git-crypt): nothing is pushed from a locked "
              "checkout"]),
            ("a plain store pushes nothing", "plain", [],
             ["brain-gate: this store is not encrypted: nothing is pushed from it"]),
        )
        for why, state, lines, want in cases:
            with self.subTest(why):
                b = load_brain()
                b._crypt_state = lambda hooks=True, _s=state: b.CryptState(_s, _s, None)

                def no_git(*a, **kw):
                    raise AssertionError("P1 read the history for a line it decides alone")
                b._blob_findings = b._message_findings = no_git
                self.assertEqual(b._pre_push("origin", lines), want)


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
