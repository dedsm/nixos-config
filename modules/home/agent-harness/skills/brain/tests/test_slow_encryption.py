"""Slow tier: encryption (git-crypt, fixed scope) on real stores — what
reaches `.git`, `brain init` with GPG keys, unlock (GPG, key file, a linked
worktree, a working file whose ciphertext is not HEAD's, interrupted unlocks,
wrong keys), auto-unlock, `--repoint`, `sync`'s fixed files, lock, a second
machine's clone, and the locked and plain states. The gate rule by rule and
P1 are test_slow_crypt_gate. The acceptance block of the encryption package
covers the same ground end to end; these pin each piece."""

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


class WhatReachesGit(StoreCase):
    @budget(3, "a commit of four files from stdin (about 1 s a commit over git-crypt), then a "
               "scan of every file and object under .git")
    def test_after_a_commit_git_holds_no_page_plaintext(self):
        marker = "a-sentence-only-this-page-holds"
        self.ok("new", "project", "p1", "--status", "active")
        self.put("projects/p1.md", (self.store / "projects" / "p1.md").read_text(
            encoding="utf-8") + f"\n{marker}\n")
        # names with spaces, read NUL-separated from stdin
        names = [f"raw/2026-12-09-note {i}.md" for i in range(3)]
        for n in names:
            self.put(n, f"note {n}: {marker}\n")
        with self.subTest("--paths-from-stdin and paths: not both"):
            r = self.b("commit", "--paths-from-stdin", "log.md", input_text="raw/x.md\0")
            self.assertEqual(r.returncode, 1)
            self.assertIn("not both", r.stderr)
        n0 = int(self.git("rev-list", "--count", "HEAD").stdout)
        r = self.b("commit", "--log", "p1 started", "--paths-from-stdin",
                   input_text="\0".join(["projects/p1.md", *names]) + "\0")
        self.assertEqual(r.returncode, 0, r.stderr)
        with self.subTest("one commit of every path from stdin"):
            self.assertEqual(int(self.git("rev-list", "--count", "HEAD").stdout), n0 + 1)
            self.assertEqual(self.git("log", "-1", "--format=%s").stdout.strip(),
                             "projects: 1 file; raw: 3 files, log")
            self.assertEqual(self.git("status", "--porcelain", "--", "raw", "projects").stdout, "")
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
        with self.subTest("no plaintext in .git's files or objects"):
            self.assertEqual(hits, [])
            self.assertNotIn(marker.encode(), objs)
            for f in ("log.md", "projects/p1.md", names[0]):
                self.assertTrue(self.blob(f"HEAD:{f}").startswith(HEADER), f)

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


class InitWithGpg(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git", "git-crypt", "gpg")
        self.keys = self.sb.gpg_keys()
        self.dest = self.sb.root / "fresh"
        self.env = {"BRAIN_DIR": str(self.dest), **tclock(DAY)}

    def init(self, *args, extra=None, **kw):
        return self.sb.brain("init", self.dest, *args, extra={**self.env, **(extra or {})}, **kw)

    @budget(4, "five refused inits (gpg resolves each key), one that makes the store and "
               "removes it, one `brain init` with a GPG recipient")
    def test_which_key_init_encrypts_to(self):
        for why, args, text in (
                ("no key at all", (), "no GPG key: pass --gpg-key, or --no-gpg"),
                ("a key without an encryption subkey", ("--gpg-key", self.keys["noenc"]),
                 "has no valid encryption key or subkey"),
                ("an id matching two keys", ("--gpg-key", "dup@example.invalid"),
                 "matches 2 keys")):
            with self.subTest(why):
                r = self.init(*args)
                self.assertEqual(r.returncode, 1)
                self.assertIn(text, r.stderr)
                self.assertFalse(self.dest.exists())     # resolved before anything is made
        with self.subTest("an unknown key leaves an empty directory empty"):
            self.dest.mkdir()
            r = self.init("--gpg-key", "NOSUCHKEY0000")
            self.assertEqual(r.returncode, 1)
            self.assertIn("gpg does not know the key NOSUCHKEY0000", r.stderr)
            self.assertEqual(list(self.dest.iterdir()), [])
            self.dest.rmdir()
        with self.subTest("a refusal after the store is made removes it"):
            def fail_hooks(mod):
                mod._install_hooks = lambda: mod.die("simulated hook failure")
            r = self.init("--no-gpg", setup=fail_hooks)
            self.assertEqual(r.returncode, 1)
            self.assertIn("simulated hook failure", r.stderr)
            self.assertFalse(self.dest.exists())
        self.sb.run(["git", "config", "--file", self.sb.env["GIT_CONFIG_GLOBAL"],
                     "user.signingkey", self.keys["main"]], check=True)
        # under another BRAIN_DIR: a bare `brain commit` would commit in that other store
        r = self.init(extra={"BRAIN_DIR": str(self.sb.root / "other")})
        self.assertEqual(r.returncode, 0, r.stderr)
        with self.subTest("user.signingkey is the default"):
            self.assertIn(f"encrypting to {self.keys['main']}", r.stderr)
        with self.subTest("a store that is not BRAIN_DIR's is named in the first commit"):
            self.assertIn(f"| BRAIN_DIR={self.dest} brain commit --paths-from-stdin", r.stdout)
        with self.subTest("sync refuses a store without a commit"):
            r = self.sb.brain("sync", extra=self.env)
            self.assertEqual(r.returncode, 1)
            self.assertIn("no commit yet: commit the store's files first", r.stderr)

    @budget(7, "init with a GPG recipient, gpg decrypting the key file, the first commit "
               "through the gate, `--deep` over it, a clone and its GPG unlock")
    def test_clone_then_unlock_with_gpg(self):
        r = self.init("--gpg-key", self.keys["main-sign"] + "!")
        self.assertEqual(r.returncode, 0, r.stderr)
        with self.subTest("a signing subkey with a bang resolves to the primary"):
            self.assertIn(f"encrypting to {self.keys['main']} (Main <main@example.invalid>)",
                          r.stderr)
            self.assertTrue((self.dest / ".git-crypt" / "keys" / "default" / "0" /
                             f"{self.keys['main']}.gpg").is_file())
            r2 = self.sb.brain("encrypt", "--verify-key", extra=self.env)
            self.assertEqual(r2.returncode, 0, r2.stderr)
        with self.subTest("the pinned git-crypt's own file equals the constant"):
            from fixture import load_brain  # noqa: PLC0415
            self.assertEqual((self.dest / ".git-crypt" / ".gitattributes").read_bytes(),
                             load_brain().GITCRYPT_ATTRIBUTES)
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


class Unlock(StoreCase):
    @budget(2, "a clone and its unlock from a key file")
    def test_a_working_file_whose_ciphertext_is_not_heads_keeps_its_content(self):
        # an older ciphertext of a page HEAD holds, encrypted by the clean filter
        older = self.sb.root / "older.md"
        older.write_text(page("first version"), encoding="utf-8")
        oid = self.git("hash-object", "-w", "--path", "PERSONAL.md", str(older)).stdout.strip()
        ciphertext = self.blob(oid)
        self.assertTrue(ciphertext.startswith(HEADER))
        self.assertNotEqual(ciphertext, self.blob("HEAD:PERSONAL.md"))
        clone = self.sb.root / "clone"
        self.sb.run([self.git_bin, "clone", "-q", self.store, clone], check=True)
        (clone / "PERSONAL.md").write_bytes(ciphertext)
        self.ok("encrypt", "--unlock", "--key-file", self.key, store=clone)
        self.assertIn("title: first version",
                      (clone / "PERSONAL.md").read_text(encoding="utf-8"))
        self.assertEqual(self.state(clone), "unlocked")

    @budget(6, "a clone, four unlocks from a key file (each decrypts files one git-crypt "
               "process at a time) and a lock (git-crypt re-encrypts the tree)")
    def test_interrupted_unlocks_heal_on_the_next_one(self):
        clone = self.locked_clone()
        with self.subTest("an unlock stopped by a tampered file"):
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
        with self.subTest("an unlock killed before the index refresh"):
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

    @budget(4, "a clone whose unlock is refused, two more refused unlocks, then an unlock "
               "from a key file")
    def test_a_wrong_or_foreign_key_is_never_installed(self):
        clone = self.sb.root / "c3"
        installed = clone / ".git" / "git-crypt" / "keys" / "default"
        with self.subTest("a key that does not decrypt the store"):
            r = self.b("clone", self.store, clone, "--key-file",
                       self.other_key(self.sb.root / "o.key"), store=clone)
            self.assertEqual(r.returncode, 1)
            self.assertIn("that key does not decrypt this store", r.stderr)
            self.assertFalse(installed.exists())
            self.assertEqual(self.state(clone), "locked")
        with self.subTest("--repoint without a key does nothing"):
            self.assertEqual(self.ok("encrypt", "--repoint", store=clone).stdout, "")
        with self.subTest("a file that is not a key"):
            bogus = self.sb.root / "bogus.key"
            bogus.write_bytes(b"not a key")
            r = self.b("encrypt", "--unlock", "--key-file", bogus, store=clone)
            self.assertEqual(r.returncode, 1)
            self.assertIn("not a git-crypt key file", r.stderr)
            self.assertFalse(installed.exists())
        with self.subTest("an installed key that does not decrypt is named, then replaced"):
            self.other_key(installed)
            r = self.b("encrypt", "--unlock", store=clone)
            self.assertEqual(r.returncode, 1)
            self.assertIn(f"{installed.resolve()} holds a key that does not decrypt this store "
                          f"— remove it", r.stderr)
            r = self.ok("encrypt", "--unlock", "--key-file", self.key, store=clone)
            self.assertIn(f"replacing {installed.resolve()}: it does not decrypt this store",
                          r.stderr)
            self.assertEqual(installed.read_bytes(), self.key.read_bytes())
            self.assertEqual(self.state(clone), "unlocked")

    @budget(3, "a linked worktree unlocked and checked out, then a sync that commits")
    def test_a_linked_worktree(self):
        """It takes the main checkout's key, and sync moves an extra
        `.gitignore` line to the info/exclude git names for it."""
        wt = self.sb.root / "wt"
        self.git("worktree", "add", "-q", "--no-checkout", "-b", "side", str(wt))
        r = self.ok("encrypt", "--unlock", store=wt)
        with self.subTest("the unlock takes the main checkout's key"):
            self.assertIn("using the key of", r.stdout)
            self.assertEqual(self.state(wt), "unlocked")
            self.assertIn("# Index", (wt / "index.md").read_text(encoding="utf-8"))
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
            self.git("config", k, v, store=wt)
        gi = wt / ".gitignore"
        gi.write_text(gi.read_text(encoding="utf-8") + "drafts/\n", encoding="utf-8")
        self.assertNotIn("extend", self.ok("sync", "--dry-run", store=wt).stdout)
        self.ok("sync", store=wt)
        with self.subTest("sync keeps .gitignore fixed and the line in git's info/exclude"):
            self.assertEqual(gi.read_bytes(), (TEMPLATES / ".gitignore").read_bytes())
            named = self.git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude",
                             store=wt).stdout.strip()
            self.assertIn("drafts/", open(named, encoding="utf-8").read().splitlines())


class LockedAndPlain(StoreCase):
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
        self.assertEqual(self.snapshot(store), before, "a refused writer changed the store")

    @budget(10, "a locked clone: three documents before its hooks, then every reader and "
                "writer in process, the session hooks, `--deep`, the git hooks and a refused "
                "git commit")
    def test_a_locked_clone(self):
        clone = self.sb.root / "clone"
        self.sb.run([self.git_bin, "clone", "-q", self.store, clone], check=True)
        locked = "store is locked (git-crypt): run `brain encrypt --unlock`"
        for verb in ("day", "health"):
            with self.subTest("a hookless clone says hooks first", verb=verb):
                r = self.b(verb, "--json", *(("--no-fetch",) if verb == "health" else ()),
                           store=clone)
                doc = json.loads(r.stdout)
                self.assertEqual(sorted(t["key"] for t in doc["tokens"]), ["hooks", "locked"])
                tok = next(t for t in doc["tokens"] if t["key"] == "locked")
                self.assertTrue(tok["remedy"].startswith("brain hooks --install"), tok)
        self.ok("hooks", "--install", store=clone)
        with self.subTest("day and the session hooks say locked"):
            doc = json.loads(self.ok("day", "--json", store=clone).stdout)
            self.assertEqual((doc["sources"]["encryption"]["state"], doc["store"]["version"],
                              doc["sources"]["dstask"]["state"], doc["summary"]["line"]),
                             ("locked", None, "skipped", "store locked — brain encrypt --unlock"))
            self.assertRegex(quiet(self.b("day", store=clone).stdout),
                             r"(?m)^brain day — \w{3} \S+ · store locked · ")
            self.assertIn("store is locked", self.b("health", "--hook", store=clone).stdout)
            self.assertIn("store is locked", self.ok("where", "--hook", "--dir", str(self.sb.root),
                                                     store=clone).stdout)
        with self.subTest("readers have nothing to read"):
            for args in READERS:
                with self.subTest(args=args):
                    # in this process: the refusal comes before any read
                    r = self.sb.brain(*args, extra={**self.env, "BRAIN_DIR": str(clone)},
                                      spawn=False)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(locked, r.stderr)
        with self.subTest("version says the store version is unknown"):
            r = self.sb.brain("version", extra={**self.env, "BRAIN_DIR": str(clone)}, spawn=False)
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stdout, r"^cli v\d+, store unknown \(locked\)$")
        with self.subTest("--deep cannot check a locked store, in either form"):
            why = "brain-gate: store is locked (git-crypt): the history cannot be decrypted here"
            r = self.b("encrypt", "--status", "--deep", store=clone)
            self.assertEqual(r.returncode, 1)
            self.assertIn(why, r.stderr)
            r = self.b("encrypt", "--status", "--deep", "--json", store=clone)
            self.assertEqual(r.returncode, 1)
            doc = json.loads(r.stdout)
            self.assertEqual((doc["state"], doc["findings"]), ("locked", [why]))
        with self.subTest("every writer refuses and writes nothing"):
            self.every_writer_refuses(clone, locked)
        with self.subTest("the commit-msg check runs G6 only, the pre-push check refuses"):
            msg = self.sb.root / "msg"
            msg.write_text("projects: 1 file\n", encoding="utf-8")
            self.ok("check", "--commit-msg", str(msg), store=clone)
            r = self.b("check", "--pre-push", "origin", "x", store=clone,
                       input_text=f"refs/heads/main {'1' * 40} refs/heads/main {'0' * 40}\n")
            self.assertEqual(r.returncode, 1)
            self.assertIn("brain-gate: store is locked", r.stderr)
        with self.subTest("a git commit is refused by G1"):
            p = clone / "PERSONAL.md"
            p.write_bytes(p.read_bytes() + b"x\n")
            self.git("add", "PERSONAL.md", store=clone)
            head = self.git("rev-parse", "HEAD", store=clone).stdout
            r = self.git("-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit",
                         "-q", "-m", "projects: 1 file", store=clone, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("store is locked (git-crypt)", r.stderr)
            self.assertEqual(self.git("rev-parse", "HEAD", store=clone).stdout, head)
        ga = clone / ".gitattributes"
        for why, change in (("differs by one byte", lambda: ga.write_bytes(ga.read_bytes() + b" ")),
                            ("was deleted", ga.unlink)):
            with self.subTest(f"a locked clone whose .gitattributes {why} is still locked"):
                change()
                st = json.loads(self.ok("encrypt", "--status", "--json", store=clone).stdout)
                self.assertEqual((st["state"], st["detail"]), ("locked", "no key on this checkout"))

    @budget(3, "a plain store: every writer in process, two documents and the session hook")
    def test_a_plain_store(self):
        plain = self.sb.mkstore("pl", plain=True)
        with self.subTest("every writer refuses and writes nothing"):
            self.every_writer_refuses(plain, "this store is not encrypted: create an encrypted "
                                             "store with `brain init`")
        with self.subTest("day names the state"):
            doc = json.loads(self.ok("day", "--json", store=plain).stdout)
            self.assertEqual(doc["sources"]["encryption"]["state"], "plain")
            self.assertIn("encryption", [t["key"] for t in doc["tokens"]])
        with self.subTest("health offers the move, not sync"):
            # `brain sync` refuses a plain store, so the only remedy is the
            # `encryption` token's: no `version_drift` beside it
            doc = json.loads(self.b("health", "--json", "--no-fetch", store=plain).stdout)
            keys = [t["key"] for t in doc["tokens"]]
            self.assertIn("encryption", keys)
            self.assertNotIn("version_drift", keys)
            self.assertNotIn("brain sync",
                             self.b("health", "--hook", "--no-fetch", store=plain).stdout)
        with self.subTest("filter keys in the global config do not make it locked"):
            gc = require_tools("git-crypt")["git-crypt"]
            for key, verb in (("filter.git-crypt.clean", "clean"),
                              ("filter.git-crypt.smudge", "smudge"),
                              ("diff.git-crypt.textconv", "diff")):
                self.sb.run([self.git_bin, "config", "--file", self.sb.env["GIT_CONFIG_GLOBAL"],
                             key, f"{gc} {verb}"], check=True)
            self.assertEqual(self.state(plain), "plain")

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
    """`_crypt_state`'s total decision, each cause with its detail and remedy,
    on one store whose config is broken and mended in turn."""

    def status(self, store=None) -> dict:
        return json.loads(self.ok("encrypt", "--status", "--json", store=store).stdout)

    @budget(3, "a dozen status runs, a refused lock and a refused writer on one store")
    def test_each_cause_with_its_detail_and_remedy(self):
        with self.subTest("unlocked"):
            self.assertEqual(self.status()["state"], "unlocked")
        with self.subTest("L1: lock refuses while textconv is cached"):
            self.git("config", "diff.git-crypt.cachetextconv", "true")
            r = self.b("encrypt", "--lock")
            self.assertEqual(r.returncode, 1)
            self.assertIn("diff.git-crypt.cachetextconv is true", r.stderr)
            self.assertEqual(self.status()["state"], "unlocked")
            self.git("config", "--unset", "diff.git-crypt.cachetextconv")
        clean = self.git("config", "--get", "filter.git-crypt.clean").stdout.strip()
        with self.subTest("the clean filter unset, the key here"):
            self.git("config", "--unset", "filter.git-crypt.clean")
            st = self.status()
            self.assertEqual((st["state"], st["detail"], st["remedy"]),
                             ("locked", "the git-crypt filter cannot run (filter.git-crypt.clean "
                                        "is not set)", "brain encrypt --repoint"))
        with self.subTest("a clean filter swapped for one that does not encrypt"):
            # every writer refuses up front
            self.git("config", "filter.git-crypt.clean", "cat")
            r = self.b("commit", "--log", "an entry")
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("store is locked (git-crypt): run `brain encrypt --repoint`", r.stderr)
        self.git("config", "filter.git-crypt.clean", clean)
        with self.subTest("a filter naming a missing program"):
            for key, verb in (("filter.git-crypt.clean", "clean"),
                              ("filter.git-crypt.smudge", "smudge"),
                              ("diff.git-crypt.textconv", "diff")):
                self.git("config", key, f"/nonexistent/git-crypt {verb}")
            st = self.status()
            self.assertEqual(st["state"], "locked")
            self.assertIn("names a missing program: /nonexistent/git-crypt", st["detail"])
            self.assertEqual(st["remedy"], "brain encrypt --repoint")
        with self.subTest("--repoint follows a new git-crypt path"):
            gc = require_tools("git-crypt")["git-crypt"]
            moved = self.sb.root / "bin" / "git-crypt"
            moved.parent.mkdir()
            moved.symlink_to(gc)
            r = self.ok("encrypt", "--repoint", extra={"BRAIN_GITCRYPT": str(moved)})
            self.assertIn(str(moved), r.stdout)
            self.assertEqual(self.git("config", "--get", "filter.git-crypt.clean"
                                      ).stdout.strip(), f"{moved} clean")
            self.assertEqual(self.status()["state"], "unlocked")


class Lock(StoreCase):
    @budget(5, "two locks, two unlocks and two status runs: git-crypt decrypts and "
               "re-encrypts the whole tree each time (measured 3.3 s under a full parallel run)")
    def test_lock_then_unlock_twice_leaves_git_clean(self):
        for n in (1, 2):
            self.ok("encrypt", "--lock")
            st = json.loads(self.ok("encrypt", "--status", "--json").stdout)
            self.assertEqual((st["state"], st["detail"], st["remedy"]),
                             ("locked", "no key on this checkout",
                              "brain encrypt --unlock (needs your GPG key)"), f"lock {n}")
            self.assertTrue((self.store / "AGENTS.md").read_bytes().startswith(HEADER),
                            f"lock {n}")
            self.ok("encrypt", "--unlock", "--key-file", self.key)
            self.assertEqual(self.git("status", "--porcelain").stdout, "", f"unlock {n}")


class UnlockedClone(StoreCase):
    """A second machine's clone (`brain clone --key-file`) behaves like the
    first: git sees no change after the unlock, so it syncs, rebases and locks."""

    @budget(7, "a clone unlocked from a key file (each file decrypted, its index entry "
               "refreshed), a sync, a commit on each machine (the second rebases over the "
               "first and pushes) and a lock")
    def test_it_syncs_rebases_pushes_and_locks(self):
        remote = self.sb.empty_repo(self.sb.root / "remote.git", bare=True)
        self.git("remote", "add", "origin", str(remote))
        # the remote's starting point: no P1 run (it has its own tests)
        self.git("push", "-q", "--no-verify", "-u", "origin", "main")
        clone = self.sb.root / "c2"
        self.ok("clone", remote, clone, "--key-file", self.key, store=clone)
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
            self.git("config", k, v, store=clone)
        with self.subTest("git sees no change after the unlock, nor after a sync"):
            self.assertEqual(self.git("status", "--porcelain", store=clone).stdout, "")
            self.ok("sync", store=clone)
            self.assertEqual(self.git("status", "--porcelain", store=clone).stdout, "")
        with self.subTest("a commit after the remote moved is rebased and pushed"):
            # different files, neither in a generated one (a new page would change
            # index.md on both machines: a conflict, test_slow_procedures' case)
            for store, name in ((self.store, "PERSONAL.md"), (clone, "README.md")):
                f = store / name
                f.write_text(f.read_text(encoding="utf-8") + "\nan edit\n", encoding="utf-8")
            self.ok("commit", "PERSONAL.md")                    # pushes
            r = self.ok("commit", "README.md", store=clone)
            self.assertIn("remote had moved — rebased local commit(s) on top and pushed",
                          r.stderr)
            self.assertEqual(self.git("rev-parse", "main", store=remote).stdout,
                             self.git("rev-parse", "HEAD", store=clone).stdout)
            self.assertIn("an edit", (clone / "PERSONAL.md").read_text(encoding="utf-8"))
            self.assertEqual(self.git("status", "--porcelain", store=clone).stdout, "")
        with self.subTest("it locks"):
            self.ok("encrypt", "--lock", store=clone)
            self.assertTrue((clone / "AGENTS.md").read_bytes().startswith(HEADER))


if __name__ == "__main__":
    unittest.main()
