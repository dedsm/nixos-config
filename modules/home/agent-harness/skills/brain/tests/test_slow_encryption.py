"""Slow tier: encryption (git-crypt, fixed scope) on real stores — the gate
failing closed, what reaches `.git`, `brain init` with GPG keys, unlock (GPG,
key file, a linked worktree, a working file whose ciphertext is not HEAD's),
`--repoint`, `sync`'s fixed files, the pre-push check, and the locked and plain
states. The acceptance block of the encryption package covers the same ground
end to end; these pin each piece."""

from __future__ import annotations

import contextlib
import json
import os
import unittest
from subprocess import PIPE

from fixture import (PYTHON, TEMPLATES, SandboxCase, budget, git_dates, quiet, require_tools,
                     tclock, tree_bytes)

DAY = "2026-12-09"
HEADER = b"\0GITCRYPT\0"


def page(title: str, extra: str = "") -> str:
    return (f"---\ntitle: {title}\nkind: project\nstatus: active\ncreated: {DAY}\n"
            f"updated: {DAY}\nowner: me\n---\n{extra}")


class StoreCase(SandboxCase):
    def setUp(self):
        super().setUp()
        tools = require_tools("git", "git-crypt")
        self.git_bin = tools["git"]
        self.store = self.sb.mkstore("enc")
        self.key = self.sb.root / "keys" / "enc.key"
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, store=None, extra=None, **kw):
        env = {**self.env, **({"BRAIN_DIR": str(store)} if store else {}), **(extra or {})}
        return self.sb.brain(*args, extra=env, **kw)

    def ok(self, *args, **kw):
        r = self.b(*args, **kw)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def git(self, *args, store=None, check=True, extra=None):
        return self.sb.git(store or self.store, *args, check=check,
                           extra={**self.env, **(extra or {})})

    def put(self, rel, text, store=None):
        p = (store or self.store) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def blob(self, spec, store=None) -> bytes:
        return self.sb.run([self.git_bin, "-C", store or self.store, "cat-file", "blob", spec],
                           text=False, check=True).stdout

    def locked_clone(self):
        """A plain `git clone` of the store with the hooks installed: no key."""
        clone = self.sb.root / "clone"
        self.sb.run([self.git_bin, "clone", "-q", self.store, clone], check=True)
        self.ok("hooks", "--install", store=clone)
        return clone

    def state(self, store=None) -> str:
        return json.loads(self.ok("encrypt", "--status", "--json", store=store).stdout)["state"]

    def failing_git(self, word):
        """BRAIN_GIT: real git, except that a call with `word` among its
        arguments fails as git does (128)."""
        shim = self.sb.root / f"git-no{word}"
        shim.write_text(f'#!/bin/sh\nfor a in "$@"; do [ "$a" = "{word}" ] && '
                        f'{{ echo "fatal: simulated {word} failure" >&2; exit 128; }}; done\n'
                        f'exec "{self.git_bin}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        return {"BRAIN_GIT": str(shim)}


class GateFailsClosed(StoreCase):
    """A git read the gate needs that fails is an error naming the failure,
    never an empty result that lets the commit through."""

    def staged_page(self):
        self.put("projects/p1.md", page("P1", "<<<<<<< ours\n"))
        self.git("add", "projects/p1.md")

    @budget(3, "a commit (about 1 s a commit over git-crypt) so that HEAD holds the page")
    def test_the_staged_diff_failing(self):
        # a page HEAD has: a new page's added lines need no diff
        self.ok("new", "project", "p1", "--status", "active")
        self.ok("commit", "--log", "p1 started", "projects/p1.md")
        self.put("projects/p1.md", (self.store / "projects" / "p1.md").read_text(
            encoding="utf-8") + "<<<<<<< ours\n")
        self.git("add", "projects/p1.md")
        r = self.b("check", "--staged", extra=self.failing_git("-U0"))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("cannot read the staged diff of projects/p1.md", r.stderr)
        self.assertIn("simulated -U0 failure", r.stderr)

    def test_the_index_listing_failing(self):
        self.staged_page()
        r = self.b("check", "--staged", extra=self.failing_git("ls-files"))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("simulated ls-files failure", r.stderr)

    def test_the_blob_read_failing(self):
        self.staged_page()
        r = self.b("check", "--staged", extra=self.failing_git("--batch"))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("simulated --batch failure", r.stderr)

    def test_with_git_working_the_same_page_is_refused_for_its_marker(self):
        self.staged_page()
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("unresolved conflict markers", r.stderr)


class Gate(StoreCase):
    def test_a_case_variant_gitattributes_is_refused(self):
        self.put("sub/.GitAttributes", "* !filter\n")
        self.put("projects/p1.md", page("P1"))
        self.git("add", "projects/p1.md")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("sub/.GitAttributes", r.stderr)

    def test_a_page_edited_after_staging_is_judged_as_staged(self):
        self.put("projects/p1.md", page("P1", "<<<<<<< ours\n"))
        self.git("add", "projects/p1.md")
        self.put("projects/p1.md", page("P1", "resolved\n"))
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("unresolved conflict markers", r.stderr)

    @budget(8, "300 files: git-crypt's clean filter on add and the gate's decrypting read, one process per file each")
    def test_paths_from_stdin(self):
        names = [f"raw/2026-12-09-note {i}.md" for i in range(300)]
        for n in names:
            self.put(n, f"note {n}\n")
        n0 = int(self.git("rev-list", "--count", "HEAD").stdout)
        r = self.b("commit", "--paths-from-stdin", input_text="\0".join(names) + "\0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(int(self.git("rev-list", "--count", "HEAD").stdout), n0 + 1)
        self.assertEqual(self.git("log", "-1", "--format=%s").stdout.strip(), "raw: 300 files")
        r = self.b("commit", "--paths-from-stdin", "log.md", input_text="raw/x.md\0")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not both", r.stderr)

    def test_deep_ignores_a_stash(self):
        self.put("projects/p1.md", page("P1"))
        self.git("add", "projects/p1.md")
        self.git("stash", "-q")
        r = self.b("encrypt", "--status", "--deep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class WhatReachesGit(StoreCase):
    @budget(2.5, "a commit (about 1 s a commit over git-crypt), then a scan of every file and object under .git")
    def test_no_page_plaintext_under_dot_git_after_a_commit(self):
        marker = "a-sentence-only-this-page-holds"
        self.ok("new", "project", "p1", "--status", "active")
        self.put("projects/p1.md", (self.store / "projects" / "p1.md").read_text(
            encoding="utf-8") + f"\n{marker}\n")
        self.ok("commit", "--log", "p1 started", "projects/p1.md")
        self.ok("check", "--staged")
        hits = []
        for root, dirs, files in os.walk(self.store / ".git"):
            if os.path.relpath(root, self.store / ".git").split(os.sep)[0] == "brain":
                continue                    # the CLI's caches: ids and dates only
            for f in files:
                with open(os.path.join(root, f), "rb") as fh:
                    data = fh.read()
                if marker.encode() in data or b"p1 started" in data:
                    hits.append(os.path.relpath(os.path.join(root, f), self.store))
        # loose objects are zlib-compressed: also check what git stores, uncompressed
        objs = self.sb.run([self.git_bin, "-C", self.store, "cat-file", "--batch-all-objects",
                            "--batch"], text=False, check=True).stdout
        self.assertEqual(hits, [])
        self.assertNotIn(marker.encode(), objs)
        self.assertTrue(self.blob("HEAD:log.md").startswith(HEADER))
        self.assertTrue(self.blob("HEAD:projects/p1.md").startswith(HEADER))

    def test_a_swapped_clean_filter_is_a_locked_store(self):
        """The filter no longer names git-crypt: every writer refuses up front."""
        self.git("config", "filter.git-crypt.clean", "cat")
        r = self.b("commit", "--log", "an entry")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("store is locked (git-crypt): run `brain encrypt --repoint`", r.stderr)

    def test_stage_text_refuses_when_the_filter_does_not_encrypt(self):
        """Past the state check (patched here), `_stage_text` itself checks
        what the clean filter produced."""
        self.git("config", "filter.git-crypt.clean", "cat")

        def unlocked(mod):
            mod._crypt_state = lambda hooks=True: mod.CryptState("unlocked", "unlocked", None)
        r = self.b("commit", "--log", "an entry", setup=unlocked)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("the clean filter did not encrypt it — refusing to stage plaintext",
                      r.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only").stdout, "")

    def test_an_empty_file_is_refused(self):
        self.put("raw/2026-12-09-empty.md", "")
        self.git("add", "raw/2026-12-09-empty.md")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("raw/2026-12-09-empty.md: empty", r.stderr)

    def test_an_empty_gitkeep_is_refused_and_normalize_fills_it(self):
        """A store moved from an older version brings empty `.gitkeep` files;
        the move's `brain normalize` gives each its line, so the gate passes."""
        keep = self.store / "projects" / ".gitkeep"
        keep.write_bytes(b"")
        self.git("add", "projects/.gitkeep")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("projects/.gitkeep: empty", r.stderr)
        self.assertIn("`brain normalize` fills an empty `.gitkeep`", r.stderr)
        self.ok("normalize")
        self.git("add", "projects/.gitkeep")
        self.ok("check", "--staged")
        self.assertEqual(self.git("status", "--porcelain").stdout, "")


class InitWithGpg(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git", "git-crypt", "gpg")
        self.keys = self.sb.gpg_keys()
        self.dest = self.sb.root / "fresh"
        self.env = {"BRAIN_DIR": str(self.dest), **tclock(DAY)}

    def init(self, *args):
        return self.sb.brain("init", self.dest, *args, extra=self.env)

    @budget(2, "`brain init` with a GPG recipient, then gpg decrypts the key file to verify it")
    def test_a_signing_subkey_with_a_bang_resolves_to_the_primary(self):
        r = self.init("--gpg-key", self.keys["main-sign"] + "!")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"encrypting to {self.keys['main']} (Main <main@example.invalid>)",
                      r.stderr)
        self.assertTrue((self.dest / ".git-crypt" / "keys" / "default" / "0" /
                         f"{self.keys['main']}.gpg").is_file())
        # the pinned git-crypt's own file equals the constant, byte for byte
        from fixture import load_brain  # noqa: PLC0415
        self.assertEqual((self.dest / ".git-crypt" / ".gitattributes").read_bytes(),
                         load_brain().GITCRYPT_ATTRIBUTES)
        r = self.sb.brain("encrypt", "--verify-key", extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_user_signingkey_is_the_default(self):
        self.sb.run(["git", "config", "--file", self.sb.env["GIT_CONFIG_GLOBAL"],
                     "user.signingkey", self.keys["main"]], check=True)
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"encrypting to {self.keys['main']}", r.stderr)

    def test_no_key_at_all_is_refused(self):
        r = self.init()
        self.assertEqual(r.returncode, 1)
        self.assertIn("no GPG key: pass --gpg-key, or --no-gpg", r.stderr)
        self.assertFalse(self.dest.exists())

    def test_a_key_without_an_encryption_subkey_is_refused(self):
        r = self.init("--gpg-key", self.keys["noenc"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("has no valid encryption key or subkey", r.stderr)
        self.assertFalse(self.dest.exists())           # resolved before anything is made

    def test_an_id_matching_two_keys_is_refused(self):
        r = self.init("--gpg-key", "dup@example.invalid")
        self.assertEqual(r.returncode, 1)
        self.assertIn("matches 2 keys", r.stderr)
        self.assertFalse(self.dest.exists())

    def test_an_unknown_key_leaves_an_empty_directory_empty(self):
        self.dest.mkdir()
        r = self.init("--gpg-key", "NOSUCHKEY0000")
        self.assertEqual(r.returncode, 1)
        self.assertIn("gpg does not know the key NOSUCHKEY0000", r.stderr)
        self.assertEqual(list(self.dest.iterdir()), [])

    @budget(6, "init with a GPG recipient, the first commit through the gate, `--deep` over it, a clone and its GPG unlock")
    def test_clone_then_unlock_with_gpg(self):
        r = self.init("--gpg-key", self.keys["main"])
        self.assertEqual(r.returncode, 0, r.stderr)
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
            self.sb.git(self.dest, "config", k, v)
        files = self.sb.git(self.dest, "ls-files", "-z", "--cached", "--others",
                            "--exclude-standard").stdout
        # BRAIN_DIR is the new store: the printed first commit needs no prefix
        self.assertIn("| brain commit --paths-from-stdin", r.stdout)
        r = self.sb.brain("commit", "--paths-from-stdin", input_text=files,
                          extra={**self.env, **git_dates(DAY)})
        self.assertEqual(r.returncode, 0, r.stderr)
        # the root commit holds git-crypt's key file: P1's check over every ref passes
        r = self.sb.brain("encrypt", "--status", "--deep", extra=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        clone = self.sb.root / "clone"
        r = self.sb.brain("clone", self.dest, clone, extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        # BRAIN_DIR names another store: the next step must name the clone
        self.assertIn(f"`BRAIN_DIR={clone} brain encrypt --unlock`", r.stdout)
        self.assertTrue((clone / ".git" / "hooks" / "pre-push").is_file())
        env = {**self.env, "BRAIN_DIR": str(clone)}
        r = self.sb.brain("encrypt", "--unlock", extra=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("# Index", (clone / "index.md").read_text(encoding="utf-8"))
        self.assertFalse((clone / "AGENTS.md").read_bytes().startswith(HEADER))
        # git sees the decrypted files as unchanged (the index was refreshed)
        self.assertEqual(self.sb.git(clone, "status", "--porcelain").stdout, "")


class InitCleanup(SandboxCase):
    def test_a_refusal_after_the_store_is_made_removes_it(self):
        require_tools("git", "git-crypt")
        dest = self.sb.root / "fresh"

        def fail_hooks(mod):
            mod._install_hooks = lambda: mod.die("simulated hook failure")
        r = self.sb.brain("init", dest, "--no-gpg", extra={"BRAIN_DIR": str(dest), **tclock(DAY)},
                          setup=fail_hooks)
        self.assertEqual(r.returncode, 1)
        self.assertIn("simulated hook failure", r.stderr)
        self.assertFalse(dest.exists())


class InitNextStep(SandboxCase):
    def test_a_store_that_is_not_brain_dirs_is_named_in_the_first_commit(self):
        """`brain init <dir>` under another BRAIN_DIR: a bare `brain commit`
        would commit in that other store."""
        require_tools("git", "git-crypt")
        dest = self.sb.root / "fresh"
        r = self.sb.brain("init", dest, "--no-gpg", spawn=False,
                          extra={"BRAIN_DIR": str(self.sb.root / "other"), **tclock(DAY)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"| BRAIN_DIR={dest} brain commit --paths-from-stdin", r.stdout)


class Unlock(StoreCase):
    @budget(5, "two commits (about 1 s a commit over git-crypt), a clone and its unlock")
    def test_a_working_file_whose_ciphertext_is_not_heads_keeps_its_content(self):
        self.ok("new", "project", "px", "--status", "active", "--title", "first version")
        self.ok("commit", "projects/px.md")
        older = self.blob("HEAD:projects/px.md")
        self.ok("set", "px", "title", "second version")
        self.ok("commit", "projects/px.md")
        clone = self.sb.root / "clone"
        self.sb.run([self.git_bin, "clone", "-q", self.store, clone], check=True)
        (clone / "projects" / "px.md").write_bytes(older)
        self.ok("encrypt", "--unlock", "--key-file", self.key, store=clone)
        self.assertIn("title: first version",
                      (clone / "projects" / "px.md").read_text(encoding="utf-8"))
        self.assertEqual(self.state(clone), "unlocked")

    @budget(1.5, "an unlock that tries the key on a blob, then checks the whole tree out "
                 "through git-crypt")
    def test_a_linked_worktree_takes_the_main_checkouts_key(self):
        wt = self.sb.root / "wt"
        self.git("worktree", "add", "-q", "--no-checkout", "-b", "side", str(wt))
        r = self.ok("encrypt", "--unlock", store=wt)
        self.assertIn("using the key of", r.stdout)
        self.assertEqual(self.state(wt), "unlocked")
        self.assertIn("# Index", (wt / "index.md").read_text(encoding="utf-8"))

    def test_a_wrong_key_file_is_refused(self):
        bogus = self.sb.root / "bogus.key"
        bogus.write_bytes(b"not a key")
        r = self.b("encrypt", "--unlock", "--key-file", bogus)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a git-crypt key file", r.stderr)

    @budget(3.5, "a clone, two unlocks from a key file (each decrypts files one git-crypt "
                 "process at a time) and a lock (git-crypt re-encrypts the tree)")
    def test_an_unlock_stopped_by_a_tampered_file_heals_on_the_next_one(self):
        clone = self.locked_clone()
        log = clone / "log.md"
        log.write_bytes(log.read_bytes() + b"an edit made while locked\n")
        r = self.b("encrypt", "--unlock", "--key-file", self.key, store=clone)
        self.assertEqual(r.returncode, 1)
        self.assertIn("log.md: could not be decrypted", r.stderr)
        # the files decrypted before it had their index entries refreshed: git
        # lists log.md and the files still ciphertext, never a decrypted one
        listed = [ln[3:] for ln in self.git("status", "--porcelain", store=clone
                                            ).stdout.splitlines()]
        self.assertIn("log.md", listed)
        self.assertFalse((clone / "AGENTS.md").read_bytes().startswith(HEADER))
        self.assertEqual([p for p in listed if p != "log.md"
                          and not (clone / p).read_bytes().startswith(HEADER)], [])
        self.git("checkout", "--", "log.md", store=clone)
        self.ok("encrypt", "--unlock", "--key-file", self.key, store=clone)
        self.assertEqual(self.git("status", "--porcelain", store=clone).stdout, "")
        self.ok("encrypt", "--lock", store=clone)

    @budget(3, "a clone, two unlocks (the second re-cleans every decrypted file to compare it)")
    def test_an_unlock_killed_before_the_index_refresh_heals_on_the_next_one(self):
        clone = self.locked_clone()

        def killed(mod):
            mod._refresh_entries = lambda paths, idx: None
        r = self.sb.brain("encrypt", "--unlock", "--key-file", self.key, setup=killed,
                          extra={**self.env, "BRAIN_DIR": str(clone)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotEqual(self.git("status", "--porcelain", store=clone).stdout, "")
        self.ok("encrypt", "--unlock", store=clone)
        self.assertEqual(self.git("status", "--porcelain", store=clone).stdout, "")

    def other_key(self, path):
        """A git-crypt key of no store here."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.sb.run([require_tools("git-crypt")["git-crypt"], "keygen", path], check=True)
        return path

    @budget(3, "a clone whose unlock is refused, then an unlock from a key file")
    def test_a_key_that_does_not_decrypt_the_store_is_never_installed(self):
        clone = self.sb.root / "c3"
        r = self.b("clone", self.store, clone, "--key-file", self.other_key(self.sb.root / "o.key"),
                   store=clone)
        self.assertEqual(r.returncode, 1)
        self.assertIn("that key does not decrypt this store", r.stderr)
        self.assertFalse((clone / ".git" / "git-crypt" / "keys" / "default").exists())
        self.assertEqual(self.state(clone), "locked")
        self.ok("encrypt", "--unlock", "--key-file", self.key, store=clone)
        self.assertEqual(self.state(clone), "unlocked")

    @budget(3, "a clone, a refused unlock, then an unlock from a key file")
    def test_an_installed_key_that_does_not_decrypt_is_named_then_replaced(self):
        clone = self.locked_clone()
        installed = self.other_key(clone / ".git" / "git-crypt" / "keys" / "default").resolve()
        r = self.b("encrypt", "--unlock", store=clone)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"{installed} holds a key that does not decrypt this store — remove it",
                      r.stderr)
        r = self.ok("encrypt", "--unlock", "--key-file", self.key, store=clone)
        self.assertIn(f"replacing {installed}: it does not decrypt this store", r.stderr)
        self.assertEqual(installed.read_bytes(), self.key.read_bytes())

    def test_repoint_follows_a_new_git_crypt_path(self):
        gc = require_tools("git-crypt")["git-crypt"]
        moved = self.sb.root / "bin" / "git-crypt"
        moved.parent.mkdir()
        moved.symlink_to(gc)
        r = self.ok("encrypt", "--repoint", extra={"BRAIN_GITCRYPT": str(moved)})
        self.assertIn(str(moved), r.stdout)
        self.assertEqual(self.git("config", "--get", "filter.git-crypt.clean").stdout.strip(),
                         f"{moved} clean")
        self.assertEqual(self.state(), "unlocked")

    def test_repoint_without_a_key_does_nothing(self):
        clone = self.sb.root / "clone"
        self.sb.run([self.git_bin, "clone", "-q", self.store, clone], check=True)
        r = self.ok("encrypt", "--repoint", store=clone)
        self.assertEqual(r.stdout, "")


class SyncFixedFiles(StoreCase):
    @budget(2, "a sync that commits (about 1 s a commit over git-crypt)")
    def test_an_extra_gitignore_line_moves_to_info_exclude(self):
        gi = self.store / ".gitignore"
        gi.write_text(gi.read_text(encoding="utf-8") + "notes/\n", encoding="utf-8")
        dry = self.ok("sync", "--dry-run").stdout
        self.assertNotIn("extend", dry)
        self.ok("sync")
        self.assertEqual(gi.read_bytes(), (TEMPLATES / ".gitignore").read_bytes())
        self.assertIn("notes/", (self.store / ".git" / "info" / "exclude").read_text(
            encoding="utf-8").splitlines())

    @budget(3, "a linked worktree unlocked and checked out, then a sync that commits")
    def test_in_a_linked_worktree_it_is_the_file_git_names(self):
        wt = self.sb.root / "wt"
        self.git("worktree", "add", "-q", "--no-checkout", "-b", "side", str(wt))
        self.ok("encrypt", "--unlock", store=wt)
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
            self.git("config", k, v, store=wt)
        gi = wt / ".gitignore"
        gi.write_text(gi.read_text(encoding="utf-8") + "drafts/\n", encoding="utf-8")
        self.ok("sync", store=wt)
        named = self.git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude",
                         store=wt).stdout.strip()
        self.assertIn("drafts/", open(named, encoding="utf-8").read().splitlines())

    def test_a_store_without_a_commit_is_refused(self):
        fresh = self.sb.root / "fresh"
        self.ok("init", fresh, "--no-gpg", store=fresh)
        r = self.b("sync", store=fresh)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no commit yet: commit the store's files first", r.stderr)


class PrePush(StoreCase):
    def setUp(self):
        super().setUp()
        self.remote = self.sb.empty_repo(self.sb.root / "remote.git", bare=True)
        self.git("remote", "add", "origin", str(self.remote))
        # the remote's starting point: no P1 run (it has its own tests)
        self.git("push", "-q", "--no-verify", "-u", "origin", "main")

    def push(self, *refs):
        return self.git("push", "origin", *refs, check=False)

    def test_a_tag_is_refused(self):
        self.git("tag", "t1")
        r = self.push("t1")
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.stderr, r"(?m)^brain-gate:.*refs/tags/t1")

    @budget(2, "a commit past the hooks, then a push the pre-push check refuses")
    def test_a_free_text_message_past_the_hook_is_refused(self):
        msg = self.sb.root / "msg"
        msg.write_text("notes about the day\n", encoding="utf-8")
        self.git("commit", "-q", "--no-verify", "--allow-empty", "-F", str(msg))
        r = self.push("main")
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.stderr, r"(?m)^brain-gate:.*not generated")

    @budget(3, "a commit (about 1 s a commit over git-crypt) the post-commit hook pushes through the pre-push check")
    def test_a_generated_encrypted_commit_goes_through(self):
        self.ok("new", "project", "p1", "--status", "active")
        self.ok("commit", "projects/p1.md")         # the post-commit hook pushes
        self.assertEqual(self.git("rev-parse", "main", store=self.remote).stdout,
                         self.git("rev-parse", "HEAD").stdout)


class LockedAndPlain(StoreCase):
    def test_readers_have_nothing_to_read(self):
        clone = self.locked_clone()
        for args in READERS:
            with self.subTest(args=args):
                # in this process: the refusal comes before any read
                r = self.sb.brain(*args, extra={**self.env, "BRAIN_DIR": str(clone)},
                                  spawn=False)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("store is locked (git-crypt): run `brain encrypt --unlock`",
                              r.stderr)

    def test_version_says_the_store_version_is_unknown(self):
        r = self.sb.brain("version", extra={**self.env, "BRAIN_DIR": str(self.locked_clone())},
                          spawn=False)
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"^cli v\d+, store unknown \(locked\)$")

    def test_deep_cannot_check_a_locked_store_in_either_form(self):
        clone = self.locked_clone()
        r = self.b("encrypt", "--status", "--deep", store=clone)
        self.assertEqual(r.returncode, 1)
        self.assertIn("brain-gate: store is locked (git-crypt): the history cannot be "
                      "decrypted here", r.stderr)
        r = self.b("encrypt", "--status", "--deep", "--json", store=clone)
        self.assertEqual(r.returncode, 1)
        doc = json.loads(r.stdout)
        self.assertEqual((doc["state"], doc["findings"]), ("locked", [
            "brain-gate: store is locked (git-crypt): the history cannot be decrypted here"]))

    def test_where_hook_says_locked(self):
        clone = self.locked_clone()
        r = self.ok("where", "--hook", "--dir", str(self.sb.root), store=clone)
        self.assertIn("store is locked", r.stdout)

    def snapshot(self, store):
        """What a refused writer must leave as it was: every working file's
        bytes and mtime, HEAD and git's index file."""
        mtimes = {p: (store / p).stat().st_mtime_ns for p in tree_bytes(store)}
        return (tree_bytes(store), mtimes, self.git("rev-parse", "HEAD", store=store).stdout,
                (store / ".git" / "index").read_bytes())

    def every_writer_refuses(self, store, message):
        before = self.snapshot(store)
        for args in WRITERS:
            with self.subTest(args=args):
                # in this process: the refusal comes before any write, so the
                # sweep pays no interpreter start per writer
                r = self.sb.brain(*args, extra={**self.env, "BRAIN_DIR": str(store)},
                                  spawn=False)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(message, r.stderr)
        self.assertEqual(self.snapshot(store), before)

    def test_every_writer_refuses_a_plain_store_and_writes_nothing(self):
        plain = self.sb.mkstore("pl", plain=True)
        self.every_writer_refuses(plain, "this store is not encrypted: create an encrypted store with `brain init`")
        doc = json.loads(self.ok("day", "--json", store=plain).stdout)
        self.assertEqual(doc["sources"]["encryption"]["state"], "plain")
        self.assertIn("encryption", [t["key"] for t in doc["tokens"]])

    def test_a_plain_store_offers_the_move_not_sync(self):
        """`brain sync` refuses a plain store, so the only remedy is the
        `encryption` token's: no `version_drift` beside it."""
        plain = self.sb.mkstore("pl", plain=True)
        doc = json.loads(self.b("health", "--json", "--no-fetch", store=plain).stdout)
        keys = [t["key"] for t in doc["tokens"]]
        self.assertIn("encryption", keys)
        self.assertNotIn("version_drift", keys)
        self.assertNotIn("brain sync", self.b("health", "--hook", "--no-fetch", store=plain).stdout)

    @budget(3, "a clone, five health runs, an unlock and a lock: git-crypt rewrites the whole "
               "tree twice")
    def test_a_locked_store_notifies_once_per_change(self):
        """§M7: its brain.toml is ciphertext, so the repeat policy is `change`
        whatever the store says; unlocking and locking again is a change."""
        clone = self.locked_clone()
        r = self.b("health", "--notify", "--no-fetch", store=clone)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("store is locked", r.stdout)
        r = self.b("health", "--notify", "--no-fetch", store=clone)
        self.assertEqual((r.returncode, quiet(r.stdout)), (0, ""))
        # unlocked (an always store): the remembered set follows; locked again: sent again
        self.ok("encrypt", "--unlock", "--key-file", str(self.key), store=clone)
        self.b("health", "--notify", "--no-fetch", store=clone)
        self.ok("encrypt", "--lock", store=clone)
        r = self.b("health", "--notify", "--no-fetch", store=clone)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("store is locked", r.stdout)

    def test_day_text_says_the_store_is_locked(self):
        r = self.b("day", store=self.locked_clone())
        self.assertRegex(quiet(r.stdout), r"(?m)^brain day — \w{3} \S+ · store locked · ")

    def test_every_writer_refuses_a_locked_store_and_writes_nothing(self):
        self.every_writer_refuses(self.locked_clone(),
                                  "store is locked (git-crypt): run `brain encrypt --unlock`")

    def test_check_commit_msg_runs_g6_only_and_pre_push_refuses(self):
        clone = self.locked_clone()
        msg = self.sb.root / "msg"
        msg.write_text("projects: 1 file\n", encoding="utf-8")
        self.ok("check", "--commit-msg", str(msg), store=clone)
        r = self.b("check", "--pre-push", "origin", "x", store=clone,
                   input_text=f"refs/heads/main {'1' * 40} refs/heads/main {'0' * 40}\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("brain-gate: store is locked", r.stderr)

    def test_a_locked_clones_commit_is_refused_by_g1(self):
        clone = self.locked_clone()
        p = clone / "PERSONAL.md"
        p.write_bytes(p.read_bytes() + b"x\n")
        self.git("add", "PERSONAL.md", store=clone)
        head = self.git("rev-parse", "HEAD", store=clone).stdout
        r = self.git("-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q",
                     "-m", "projects: 1 file", store=clone, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("store is locked (git-crypt)", r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", store=clone).stdout, head)

    def test_a_hookless_clone_says_hooks_first(self):
        """A plain `git clone`: the `hooks` token beside `locked`, and the
        locked remedy starts with installing them."""
        clone = self.sb.root / "clone"
        self.sb.run([self.git_bin, "clone", "-q", self.store, clone], check=True)
        for verb in ("day", "health"):
            with self.subTest(verb=verb):
                r = self.b(verb, "--json", *(("--no-fetch",) if verb == "health" else ()),
                           store=clone)
                doc = json.loads(r.stdout)
                self.assertEqual(sorted(t["key"] for t in doc["tokens"]), ["hooks", "locked"])
                locked = next(t for t in doc["tokens"] if t["key"] == "locked")
                self.assertTrue(locked["remedy"].startswith("brain hooks --install"), locked)
        self.ok("hooks", "--install", store=clone)
        doc = json.loads(self.ok("day", "--json", store=clone).stdout)
        self.assertEqual((doc["sources"]["encryption"]["state"], doc["store"]["version"],
                          doc["sources"]["dstask"]["state"], doc["summary"]["line"]),
                         ("locked", None, "skipped", "store locked — brain encrypt --unlock"))
        self.assertIn("store is locked", self.b("health", "--hook", store=clone).stdout)


# gpg as git's `gpg.program`: it logs each run, fails as a cancelled pinentry
# does with BRAIN_FAKE_GPG_FAIL, waits for a line on its stdin (the CLI's) with
# BRAIN_FAKE_GPG_WAIT, and prints the store's key file as the decrypted key.
FAKE_GPG = ('#!/bin/sh\necho run >> "$BRAIN_FAKE_GPG_LOG"\n'
            '[ -z "$BRAIN_FAKE_GPG_FAIL" ] || { echo "gpg: decryption failed: Operation '
            'cancelled" >&2; exit 2; }\n'
            '[ -z "$BRAIN_FAKE_GPG_WAIT" ] || read _\n'
            'exec cat "$BRAIN_FAKE_GPG_KEY"\n')
LOCKED = "brain: store is locked (git-crypt): run `brain encrypt --unlock` (needs your GPG key)"
# Holds an exclusive flock on argv[1], says "held", and lets go at a line on stdin.
HOLD_LOCK = ("import fcntl, sys\nf = open(sys.argv[1], 'a')\nfcntl.flock(f, fcntl.LOCK_EX)\n"
             "print('held', flush=True)\nsys.stdin.readline()\n")


class AutoUnlock(StoreCase):
    """A writer or page reader that finds the store locked for want of the
    key runs the unlock itself when a pinentry can ask (BRAIN_TEST_PINENTRY
    stands for a terminal or a display), and otherwise refuses as before. The
    recipient's gpg is FAKE_GPG, so no test reaches a real gpg or pinentry."""

    def setUp(self):
        super().setUp()
        self.clone = self.locked_clone()
        recipients = self.clone / ".git-crypt" / "keys" / "default" / "0"
        recipients.mkdir(parents=True, exist_ok=True)
        (recipients / "0000.gpg").write_bytes(b"read by the fake gpg's caller only\n")
        gpg = self.sb.root / "fake-gpg"
        gpg.write_text(FAKE_GPG, encoding="utf-8")
        gpg.chmod(0o755)
        self.git("config", "gpg.program", str(gpg), store=self.clone)
        self.gpg_log = self.sb.root / "gpg.log"
        self.cenv = {**self.env, "BRAIN_DIR": str(self.clone), "BRAIN_TEST_PINENTRY": "1",
                     "BRAIN_FAKE_GPG_LOG": str(self.gpg_log),
                     "BRAIN_FAKE_GPG_KEY": str(self.key)}

    def gpg_runs(self) -> int:
        return len(self.gpg_log.read_text(encoding="utf-8").splitlines()) \
            if self.gpg_log.exists() else 0

    def until(self, stream, needle):
        seen = []
        for line in iter(stream.readline, ""):
            seen.append(line)
            if needle in line:
                return
        self.fail(f"no {needle!r} in: {''.join(seen)}")

    @budget(4, "two CLI processes on one clone, one of them unlocking it (a git-crypt process "
               "per decrypted file)")
    def test_two_commands_at_once_unlock_once_and_both_carry_on(self):
        want = self.ok("q", "--status", "active").stdout      # the unlocked store's answer
        argv = self.sb.brain_argv("q", "--status", "active")
        a = self.sb.popen(argv, extra={**self.cenv, "BRAIN_FAKE_GPG_WAIT": "1"}, stdin=PIPE,
                          stdout=PIPE, stderr=PIPE, text=True)
        procs = [a]
        try:
            self.until(a.stderr, "unlocking it first")    # a holds the lock; its gpg waits
            b = self.sb.popen(argv, extra=self.cenv, stdout=PIPE, stderr=PIPE, text=True)
            procs.append(b)
            self.until(b.stderr, "another command is unlocking the store: waiting for it")
            a.stdin.write("\n")
            a.stdin.close()
            (out_a, err_a), (out_b, err_b) = a.communicate(timeout=60), b.communicate(timeout=60)
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        self.assertEqual((a.returncode, b.returncode), (0, 0), err_a + err_b)
        self.assertEqual((out_a, out_b), (want, want))
        self.assertIn("carrying on", err_a)
        self.assertEqual(self.gpg_runs(), 1)                 # one prompt for both
        self.assertEqual(self.state(self.clone), "unlocked")
        self.assertEqual(self.git("status", "--porcelain", "-uno", store=self.clone).stdout, "")

    @budget(4, "a clone with its key in but every file ciphertext, a CLI process waiting on "
               "the unlock lock, and that clone's decryption (a git-crypt process per file)")
    def test_a_command_waits_while_an_unlock_is_still_decrypting(self):
        """Past the PIN step the state already says `unlocked` while the files
        are being decrypted: a command started then waits for the unlock to
        finish instead of reading ciphertext."""
        want = self.ok("q", "--status", "active").stdout
        key = self.clone / ".git" / "git-crypt" / "keys" / "default"
        key.parent.mkdir(parents=True)
        key.write_bytes(self.key.read_bytes())
        self.ok("encrypt", "--repoint", store=self.clone)          # key and filter: "unlocked"
        self.assertTrue((self.clone / "AGENTS.md").read_bytes().startswith(HEADER))
        lock = self.clone / ".git" / "brain" / "unlock.lock"
        lock.parent.mkdir(exist_ok=True)
        # the unlocking command's lock, held by a process of its own until told
        holder = self.sb.popen([PYTHON, "-c", HOLD_LOCK, str(lock)], stdin=PIPE, stdout=PIPE,
                               text=True)
        procs = [holder]
        try:
            self.assertEqual(holder.stdout.readline(), "held\n")
            b = self.sb.popen(self.sb.brain_argv("q", "--status", "active"), extra=self.cenv,
                              stdout=PIPE, stderr=PIPE, text=True)
            procs.append(b)
            self.until(b.stderr, "waiting for it to finish")

            def holds_the_lock(mod):        # this run is the unlock the holder's lock covers
                mod._unlock_lock = lambda: contextlib.nullcontext(False)
                mod._await_unlock_in_progress = lambda: None
            r = self.sb.brain("encrypt", "--unlock", extra=self.cenv, setup=holds_the_lock)
            self.assertEqual(r.returncode, 0, r.stderr)
            holder.stdin.write("\n")
            holder.stdin.close()
            out_b, err_b = b.communicate(timeout=60)
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                p.wait()
            holder.stdout.close()
        self.assertEqual((b.returncode, out_b), (0, want), err_b)
        self.assertEqual(self.gpg_runs(), 0)

    @budget(3, "a locked clone, then a dozen in-process CLI runs on it")
    def test_it_refuses_as_before_where_it_must_not_ask_or_cannot(self):
        key = self.clone / ".git" / "git-crypt" / "keys" / "default"
        before = (tree_bytes(self.clone), (self.clone / ".git" / "index").read_bytes())
        cases = (
            ("no terminal or display", ("q", "--status", "active"), {"BRAIN_TEST_PINENTRY": "0"}),
            ("a --json read", ("perf", "q", "--json"), {}),
            ("the session hook", ("where", "--hook", "--dir", str(self.sb.root)), {}),
            ("the mod's write path", ("do", "--json", "set", "q", "status", "done"), {}),
            ("the commit gate", ("check",), {}),
            ("run by git", ("q", "--status", "active"), {"GIT_EXEC_PATH": "/x"}),
        )
        for why, args, extra in cases:
            with self.subTest(why):
                r = self.sb.brain(*args, extra={**self.cenv, **extra}, spawn=False)
                self.assertNotIn("unlocking it first", r.stderr)
                if args[0] == "q":
                    self.assertEqual((r.returncode, r.stderr.splitlines()[-1]), (1, LOCKED))
        self.assertEqual(self.gpg_runs(), 0)
        with self.subTest("a cancelled pinentry"):
            r = self.sb.brain("new", "project", "q", spawn=False,
                              extra={**self.cenv, "BRAIN_FAKE_GPG_FAIL": "1"})
            self.assertEqual(r.returncode, 1)
            self.assertIn("Operation cancelled", r.stderr)
            self.assertEqual(r.stderr.splitlines()[-1], LOCKED)
            self.assertEqual(self.gpg_runs(), 1)
        self.assertFalse(key.exists())
        self.assertEqual((tree_bytes(self.clone), (self.clone / ".git" / "index").read_bytes()),
                         before)
        with self.subTest("the key here, the filter broken: --repoint's case"):
            key.parent.mkdir(parents=True)
            key.write_bytes(self.key.read_bytes())
            r = self.sb.brain("q", "--status", "active", extra=self.cenv, spawn=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("run `brain encrypt --repoint`", r.stderr)
            self.assertEqual(self.gpg_runs(), 1)


# Every page reader of §D7's table, with arguments the parser accepts: in a
# locked store each has nothing to read.
READERS = (("q", "--status", "active"), ("links",), ("review",), ("activity",),
           ("meet", "pat-doe", "--prep"), ("meet", "pat-doe", "--list"), ("perf", "q"),
           ("perf", "q", "--json"), ("log", "--for", "q"), ("config", "--page", "q"),
           ("reindex", "--check"), ("where",))

# Every writer, `commit` and `sync`, with arguments the parser accepts: in a
# locked or plain store each refuses before it touches a file.
WRITERS = (("new", "project", "q"), ("set", "q", "status", "done"), ("unset", "q", "due"),
           ("tag", "q", "+x"), ("done", "q"), ("mv", "q", "r"), ("log", "an entry"),
           ("capture", "a thought"), ("meet", "pat-doe"), ("evidence", "a line"),
           ("perf", "q", "--write"), ("perf", "--new"), ("reindex",), ("normalize",),
           ("rotate-log", "--force"), ("track", "q"), ("ignore",), ("snooze",),
           ("version", "--stamp"), ("commit", "--log", "x"), ("sync",))


class States(StoreCase):
    """`_crypt_state`'s total decision, each cause with its detail and remedy."""

    def status(self, store=None) -> dict:
        return json.loads(self.ok("encrypt", "--status", "--json", store=store).stdout)

    def test_unlocked(self):
        self.assertEqual(self.status()["state"], "unlocked")

    def test_filter_keys_in_the_global_config_do_not_make_a_plain_store_locked(self):
        plain = self.sb.mkstore("pl", plain=True)
        gc = require_tools("git-crypt")["git-crypt"]
        for key, verb in (("filter.git-crypt.clean", "clean"), ("filter.git-crypt.smudge", "smudge"),
                          ("diff.git-crypt.textconv", "diff")):
            self.sb.run([self.git_bin, "config", "--file", self.sb.env["GIT_CONFIG_GLOBAL"], key,
                         f"{gc} {verb}"], check=True)
        self.assertEqual(self.status(plain)["state"], "plain")

    def test_after_lock(self):
        self.ok("encrypt", "--lock")
        st = self.status()
        self.assertEqual((st["state"], st["detail"], st["remedy"]),
                         ("locked", "no key on this checkout",
                          "brain encrypt --unlock (needs your GPG key)"))

    def test_the_clean_filter_unset_with_the_key_here(self):
        self.git("config", "--unset", "filter.git-crypt.clean")
        st = self.status()
        self.assertEqual((st["state"], st["detail"], st["remedy"]),
                         ("locked", "the git-crypt filter cannot run (filter.git-crypt.clean is "
                                    "not set)", "brain encrypt --repoint"))

    def test_a_filter_naming_a_missing_program(self):
        for key, verb in (("filter.git-crypt.clean", "clean"), ("filter.git-crypt.smudge", "smudge"),
                          ("diff.git-crypt.textconv", "diff")):
            self.git("config", key, f"/nonexistent/git-crypt {verb}")
        st = self.status()
        self.assertEqual(st["state"], "locked")
        self.assertIn("names a missing program: /nonexistent/git-crypt", st["detail"])
        self.assertEqual(st["remedy"], "brain encrypt --repoint")

    def test_a_locked_clone_whose_gitattributes_differs_by_one_byte(self):
        clone = self.locked_clone()
        ga = clone / ".gitattributes"
        ga.write_bytes(ga.read_bytes() + b" ")
        st = self.status(clone)
        self.assertEqual((st["state"], st["detail"]), ("locked", "no key on this checkout"))

    def test_a_locked_clone_whose_gitattributes_was_deleted(self):
        clone = self.locked_clone()
        (clone / ".gitattributes").unlink()
        st = self.status(clone)
        self.assertEqual((st["state"], st["detail"]), ("locked", "no key on this checkout"))


class Lock(StoreCase):
    def test_l1_refuses_while_textconv_is_cached(self):
        self.git("config", "diff.git-crypt.cachetextconv", "true")
        r = self.b("encrypt", "--lock")
        self.assertEqual(r.returncode, 1)
        self.assertIn("diff.git-crypt.cachetextconv is true", r.stderr)
        self.assertEqual(json.loads(self.ok("encrypt", "--status", "--json").stdout)["state"],
                         "unlocked")

    @budget(4, "two locks and two unlocks: git-crypt decrypts and re-encrypts the whole tree "
               "each time (measured 3.3 s under a full parallel run)")
    def test_lock_then_unlock_twice_leaves_git_clean(self):
        for _ in range(2):
            self.ok("encrypt", "--lock")
            self.assertTrue((self.store / "AGENTS.md").read_bytes().startswith(HEADER))
            self.ok("encrypt", "--unlock", "--key-file", self.key)
            self.assertEqual(self.git("status", "--porcelain").stdout, "")


class UnlockedClone(StoreCase):
    """A second machine's clone (`brain clone --key-file`) behaves like the
    first: git sees no change after the unlock, so it syncs, rebases and locks."""

    def setUp(self):
        super().setUp()
        self.remote = self.sb.empty_repo(self.sb.root / "remote.git", bare=True)
        self.git("remote", "add", "origin", str(self.remote))
        # the remote's starting point: no P1 run (it has its own tests)
        self.git("push", "-q", "--no-verify", "-u", "origin", "main")
        self.clone = self.sb.root / "c2"
        self.ok("clone", self.remote, self.clone, "--key-file", self.key, store=self.clone)
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
            self.git("config", k, v, store=self.clone)

    @budget(2.5, "a clone unlocked from a key file, a sync and a lock (git-crypt re-encrypts the tree)")
    def test_status_is_clean_sync_runs_and_lock_works(self):
        self.assertEqual(self.git("status", "--porcelain", store=self.clone).stdout, "")
        self.ok("sync", store=self.clone)
        self.assertEqual(self.git("status", "--porcelain", store=self.clone).stdout, "")
        self.ok("encrypt", "--lock", store=self.clone)

    @budget(6, "a clone unlocked from a key file (each file decrypted, its index entry refreshed), then a commit on each machine; the second rebases over the first and pushes")
    def test_a_commit_after_the_remote_moved_is_rebased_and_pushed(self):
        # different files, neither in a generated one (a new page would change
        # index.md on both machines: a conflict, test_slow_procedures' case)
        for store, name in ((self.store, "PERSONAL.md"), (self.clone, "README.md")):
            f = store / name
            f.write_text(f.read_text(encoding="utf-8") + "\nan edit\n", encoding="utf-8")
        self.ok("commit", "PERSONAL.md")                    # pushes
        r = self.ok("commit", "README.md", store=self.clone)
        self.assertIn("remote had moved — rebased local commit(s) on top and pushed", r.stderr)
        self.assertEqual(self.git("rev-parse", "main", store=self.remote).stdout,
                         self.git("rev-parse", "HEAD", store=self.clone).stdout)
        self.assertIn("an edit", (self.clone / "PERSONAL.md").read_text(encoding="utf-8"))
        self.assertEqual(self.git("status", "--porcelain", store=self.clone).stdout, "")


class ConflictProcedure(StoreCase):
    """Two resolutions of a stopped rebase that the gate refuses although the
    file is right: `log.md` staged in plaintext (G2) and git's own message with
    its `# Conflicts:` lines (G6). The manual's procedure itself, run from the
    shipped blocks, is test_slow_procedures.TwoMachines."""

    def sides(self, path: str, merge) -> None:
        merge.mkdir(parents=True, exist_ok=True)
        for n in ("1", "2", "3"):
            r = self.git("cat-file", "--filters", f":{n}:{path}", check=False)
            (merge / n).write_text(r.stdout if r.returncode == 0 else "", encoding="utf-8")

    @budget(12, "a commit on each machine, a clone and unlock, a stopped rebase and two "
                "refused resolutions (about 1 s a commit)")
    def test_a_plaintext_stage_and_gits_own_message_are_refused(self):
        remote = self.sb.empty_repo(self.sb.root / "remote.git", bare=True)
        self.git("remote", "add", "origin", str(remote))
        # the remote's starting point: no P1 run (it has its own tests)
        self.git("push", "-q", "--no-verify", "-u", "origin", "main")
        c2 = self.sb.root / "c2"
        self.ok("clone", remote, c2, "--key-file", self.key, store=c2)
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
            self.git("config", k, v, store=c2)
        self.put("projects/shared.md", page("Shared", "from the second machine\n"), store=c2)
        self.ok("commit", "--log", "entry from the second machine", "projects/shared.md",
                store=c2)
        self.put("projects/shared.md", page("Shared", "from the first machine\n"))
        self.ok("commit", "--log", "entry from the first machine", "projects/shared.md")
        self.git("pull", "-q", "--rebase", "origin", "main", check=False)
        self.assertEqual(self.git("diff", "--name-only", "--diff-filter=U").stdout.split(),
                         ["log.md", "projects/shared.md"])
        self.put("projects/shared.md", page("Shared", "from the first machine\n"
                                                      "from the second machine\n"))
        self.git("add", "projects/shared.md")
        merge = self.store / "tmp" / "merge"
        self.sides("log.md", merge)
        union = self.sb.run([self.git_bin, "merge-file", "--union", "-p", merge / "2",
                             merge / "1", merge / "3"]).stdout
        (self.store / "log.md").write_text(union, encoding="utf-8")
        # the union, staged past the filter, is refused by G2
        self.git("-c", "filter.git-crypt.clean=cat", "-c", "filter.git-crypt.required=false",
                 "add", "log.md")
        r = self.git("commit", "-q", "-C", "REBASE_HEAD", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("log.md: staged in plaintext", r.stderr)
        # staged properly, git's own message (its `# Conflicts:` lines) is refused by G6.
        # --renormalize: the file is byte for byte what the bypass staged, so when
        # the index was written in a later second than the file, a plain `add`
        # trusts the stat data and keeps the plaintext (a flake under load)
        self.git("add", "--renormalize", "log.md")
        self.assertG6Refused(self.git("commit", "--no-edit", check=False))


if __name__ == "__main__":
    unittest.main()
