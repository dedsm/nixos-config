"""Slow tier: the hooks the CLI installs (`brain hooks`), the `hooks` check
against git's own view of the hooks directory, and the post-commit auto-push
against a bare remote. The shims' text and the check's file problems are
test_fast_hooks'."""

from __future__ import annotations

import os
import unittest

from fixture import SandboxCase, budget, git_dates, load_brain, quiet, require_tools, tclock

DAY = "2026-12-09"
GATE = "commit gate not installed: run `brain hooks --install`"
BAD_PAGE = "---\ntitle: Bad\nkind: project\nstatus: sideways\n---\n"


class HookCase(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp2")
        self.hooks = self.store / ".git" / "hooks"
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, extra=None, cwd=None):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})}, cwd=cwd)

    def ok(self, *args, **kw):
        r = self.b(*args, **kw)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def git(self, *args, check=True):
        return self.sb.git(self.store, *args, extra=self.env, check=check)

    def count(self) -> str:
        return self.git("rev-list", "--count", "HEAD").stdout

    def problems(self, step) -> str:
        r = self.b("hooks", "--check")
        self.assertEqual(r.returncode, 1, f"{step}: {r.stdout}{r.stderr}")
        return r.stdout + r.stderr

    def shims(self) -> dict:
        return {n: (self.hooks / n).read_bytes() for n in load_brain().HOOKS}


class Install(HookCase):
    @budget(2, "three CLI runs over a real store, each asking git where it runs hooks from")
    def test_install_pins_the_local_hookspath_and_is_idempotent(self):
        got = self.git("config", "--local", "--get", "core.hooksPath").stdout.strip()
        self.assertTrue(os.path.isabs(got), got)
        self.assertEqual(os.path.realpath(got), os.path.realpath(self.hooks))
        before = self.shims()
        self.ok("hooks", "--install")
        self.ok("hooks", "--install")
        self.assertEqual(self.shims(), before)
        r = self.ok("hooks", "--check")
        self.assertEqual((r.stdout, quiet(r.stderr)), ("hooks: installed\n", ""))
        with self.subTest("without a git store"):
            r = self.b("hooks", "--install", extra={"BRAIN_DIR": str(self.sb.root / "nope")})
            self.assertEqual(r.returncode, 1)
            self.assertIn("is not a git repository", r.stderr)


class Check(HookCase):
    @budget(3.6, "health twice, a refused commit, the install and a commit through the real gate and the hooks (about 1 s over git-crypt)")
    def test_a_broken_hook_blocks_brain_commit_until_install_repairs_it(self):
        with self.subTest("an installed store has no hooks token"):
            self.assertNotIn("hooks", self.b("health", "--no-fetch").stdout)
        pre = self.hooks / "pre-commit"
        pre.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        pre.chmod(0o644)
        with self.subTest("the check names it"):
            out = self.problems("broken")
            self.assertIn("pre-commit: not executable", out)
            self.assertIn("pre-commit: no `# brain-hook pre-commit v1` marker", out)
        with self.subTest("health raises the hooks token"):
            r = self.b("health", "--no-fetch")
            self.assertEqual(r.returncode, 1)
            self.assertIn("brain hooks --install", r.stdout)
        self.ok("new", "project", "p0", "--status", "active")
        with self.subTest("brain commit refuses"):
            n = self.count()
            r = self.b("commit", "projects/p0.md")
            self.assertEqual(r.returncode, 1)
            self.assertIn(GATE, r.stderr)
            self.assertEqual(self.count(), n)
        with self.subTest("install repairs it"):
            self.ok("hooks", "--install")
            self.ok("hooks", "--check")
            self.assertIn("# brain-hook pre-commit v1", pre.read_text(encoding="utf-8"))
        with self.subTest("the repaired pre-commit regenerates the index from the staged tree"):
            self.ok("commit", "projects/p0.md")
            self.assertIn("[[p0]]", self.git("show", "--textconv", "HEAD:index.md").stdout)

    @budget(2.5, "hooks checks over a real store and a plain `git commit` the gate refuses (over git-crypt)")
    def test_git_must_run_the_stores_own_hooks_directory(self):
        elsewhere = self.sb.root / "elsewhere-hooks"
        elsewhere.mkdir()
        gitconfig = self.sb.env["GIT_CONFIG_GLOBAL"]
        self.sb.run(["git", "config", "--file", gitconfig, "core.hooksPath", elsewhere],
                    check=True)
        with self.subTest("a global hooksPath does not divert the store's hooks"):
            out = self.git("rev-parse", "--git-path", "hooks").stdout.strip()
            self.assertEqual(os.path.realpath(os.path.join(self.store, out)),
                             os.path.realpath(self.hooks))
            self.ok("hooks", "--check")
            # and the gate really runs: a page that fails the schema is refused
            (self.store / "projects" / "bad.md").write_text(BAD_PAGE, encoding="utf-8")
            self.git("add", "projects/bad.md")
            r = self.sb.git(self.store, "commit", "-qm", "projects: 1 file", extra=self.env,
                            check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("error:", r.stderr)
        with self.subTest("a local hooksPath elsewhere"):
            self.git("config", "--local", "core.hooksPath", str(elsewhere))
            self.assertIn("core.hooksPath", self.problems("local elsewhere"))
        with self.subTest("the global one with the local value removed"):
            self.git("config", "--local", "--unset", "core.hooksPath")
            self.assertIn("core.hooksPath", self.problems("global"))


class Init(SandboxCase):
    @budget(1.5, "a real `brain init`: templates, git, git-crypt with a symmetric key, the hooks")
    def test_init_scaffolds_a_store_with_hooks_and_no_commit(self):
        require_tools("git")
        dest = self.sb.root / "fresh"
        env = {"BRAIN_DIR": str(self.sb.root / "unused"), **tclock(DAY)}
        # init.defaultBranch=master in the isolated global config: init must still say main
        self.sb.run(["git", "config", "--file", self.sb.env["GIT_CONFIG_GLOBAL"],
                     "init.defaultBranch", "master"], check=True)
        r = self.sb.brain("init", str(dest), "--no-gpg", extra=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.sb.git(dest, "symbolic-ref", "--short", "HEAD").stdout.strip(),
                         "main")
        self.assertEqual(self.sb.git(dest, "rev-list", "--all", "--count").stdout.strip(), "0")
        self.assertEqual((dest / ".brain-version").read_text(encoding="utf-8").strip(),
                         str(load_brain().TEMPLATE_VERSION))
        self.assertNotIn("1970-01-01", (dest / "index.md").read_text(encoding="utf-8"))
        r = self.sb.brain("hooks", "--check", extra={**env, "BRAIN_DIR": str(dest)})
        self.assertEqual(r.returncode, 0, r.stderr)


class PreCommit(HookCase):
    """The pre-commit hook judges the staged tree of the repository it runs in
    (whatever BRAIN_DIR says), and a reindex that raises is not the gate's
    verdict: the hook still judges, and says nothing about the reindex."""

    def pre_commit(self):
        def setup(b):
            def raiser():
                raise RuntimeError("simulated reindex failure")
            b._reindex_staged = raiser
        other = self.sb.root / "other"
        other.mkdir(exist_ok=True)
        return self.sb.brain("hook", "pre-commit", extra={**self.env, "BRAIN_DIR": str(other)},
                             cwd=self.store, setup=setup)

    @budget(2, "two gate runs over git-crypt's decrypting reads")
    def test_the_hook_judges_its_repository_without_its_reindex(self):
        bad = self.store / "projects" / "bad.md"
        with self.subTest("a bad staged page is still refused"):
            bad.write_text(BAD_PAGE, encoding="utf-8")
            self.git("add", "projects/bad.md")
            r = self.pre_commit()
            self.assertEqual(r.returncode, 1)
            self.assertIn("error: projects/bad.md: status 'sideways' not in", r.stderr)
            self.assertNotIn("simulated", r.stdout + r.stderr)
        self.git("rm", "-q", "--cached", "projects/bad.md")
        bad.unlink()
        with self.subTest("a good staged page still passes"):
            self.ok("new", "project", "p1")
            self.git("add", "projects/p1.md")
            r = self.pre_commit()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("simulated", r.stdout + r.stderr)
            # the reindex did not run: index.md is not staged
            self.assertEqual(self.git("diff", "--cached", "--name-only").stdout,
                             "projects/p1.md\n")


class PostCommit(HookCase):
    def setUp(self):
        super().setUp()
        self.remote = self.sb.root / "remote.git"
        self.sb.empty_repo(self.remote, bare=True)
        self.git("remote", "add", "origin", str(self.remote))
        # the remote's starting point: no P1 run (it has its own tests)
        self.git("push", "-q", "--no-verify", "origin", "main")

    def remote_head(self) -> str:
        return self.sb.run(["git", "--git-dir", self.remote, "rev-parse", "main"],
                           check=True).stdout.strip()

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").stdout.strip()

    def commit_page(self, slug):
        self.ok("new", "project", slug, "--status", "active")
        return self.ok("commit", f"projects/{slug}.md")

    def post_commit_inproc(self):
        """`brain hook post-commit` in this process, its detached warm recorded
        and not started (so none outlives the test). (exit code, warm argvs)."""
        started = []

        def setup(b):
            real_run = b._run

            def run(cmd, timeout=None, **kw):
                if kw.pop("detach", False):
                    started.append(cmd[-2:])
                    return b.RunResult("ok", "", "")
                return real_run(cmd, timeout, **kw)
            b._run = run
        # BRAIN_TEST_WARM: under BRAIN_TEST=1 the hook starts no warm otherwise
        r = self.sb.brain("hook", "post-commit", extra={**self.env, "BRAIN_TEST_WARM": "1"},
                          cwd=self.store, setup=setup)
        return r, started

    @budget(8, "three commits through the real gate and the hooks (about 1 s each over git-crypt), each pushed or refused by a bare remote, and two in-process post-commit runs")
    def test_the_push_after_a_commit(self):
        with self.subTest("a plain push"):
            self.commit_page("p1")
            self.assertEqual(self.remote_head(), self.head())
        with self.subTest("the push's stderr is not discarded"):
            # a remote that refuses every push, with a hook that says why
            (self.remote / "hooks").mkdir(exist_ok=True)
            refuse = self.remote / "hooks" / "pre-receive"
            refuse.write_text("#!/bin/sh\necho 'refused: for a test' >&2\nexit 1\n",
                              encoding="utf-8")
            refuse.chmod(0o755)
            r = self.commit_page("p2")
            self.assertIn("refused: for a test", r.stderr)
            self.assertNotEqual(self.remote_head(), self.head())
            refuse.unlink()
        with self.subTest("a detached HEAD pushes nothing, a branch does"):
            self.ok("new", "project", "p3", "--status", "active")
            self.git("add", "projects/p3.md")
            self.git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "projects: 1 file")
            remote = self.remote_head()
            self.git("checkout", "-q", "--detach")
            r, started = self.post_commit_inproc()
            self.assertEqual((r.returncode, r.stdout, quiet(r.stderr)), (0, "", ""))
            self.assertEqual(self.remote_head(), remote)               # nothing pushed
            self.assertEqual(started, [["activity", "--warm"]])        # only the warm
            self.git("checkout", "-q", "main")
            r, _ = self.post_commit_inproc()                            # on a branch it pushes
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.remote_head(), self.head())
        with self.subTest("no origin does nothing"):
            self.git("remote", "remove", "origin")
            r = self.commit_page("p4")
            self.assertEqual(quiet(r.stderr), "")

    @budget(6.5, "another clone's commit and push, then two commits here through the real gate and the hooks (about 1 s each over git-crypt), the second rebased over the remote")
    def test_a_moved_remote(self):
        clone = self.sb.root / "clone"
        self.sb.run(["git", "clone", "-q", self.remote, clone], check=True)
        for k, v in (("user.name", "o"), ("user.email", "o@example.invalid")):
            self.sb.git(clone, "config", k, v)
        (clone / "resources").mkdir(exist_ok=True)
        (clone / "resources" / "theirs.md").write_text(
            f"---\ntitle: theirs\nkind: resource\nstatus: active\ncreated: {DAY}\n"
            f"updated: {DAY}\nowner: me\n---\n", encoding="utf-8")
        for cmd in (["add", "-A"], ["commit", "-qm", "resources: 1 file"],
                    ["push", "-q", "origin", "main"]):
            self.sb.git(clone, *cmd)
        readme = self.store / "README.md"
        with self.subTest("with another session's uncommitted edit it is left unpushed"):
            readme.write_text("another session's edit\n", encoding="utf-8")
            r = self.commit_page("p1")
            self.assertIn("not pushed", r.stderr)
            self.assertNotEqual(self.remote_head(), self.head())
            self.assertEqual(readme.read_text(encoding="utf-8"), "another session's edit\n")
        self.git("checkout", "--", "README.md")
        with self.subTest("with a clean tree the next commit rebases over it and pushes"):
            r = self.commit_page("p2")
            self.assertIn("remote had moved — rebased local commit(s) on top and pushed", r.stderr)
            self.assertEqual(self.remote_head(), self.head())
            self.assertTrue((self.store / "resources" / "theirs.md").is_file())
            self.assertEqual(self.git("log", "--format=%s", "-3").stdout.splitlines(),
                             ["projects: 1 file", "projects: 1 file", "resources: 1 file"])


class SessionHooksNameTheStore(SandboxCase):
    """The SessionStart texts name the store they work in (design v21 §2.6,
    §8.2): `health --hook` and `where --hook` add `store: <path>` for a store
    other than the default and stay silent about the default; `where --hook`
    warns from inside another brain store's folder, not from its own."""

    @budget(2, "two store copies and five hook runs over git-crypt's decrypting reads")
    def test_the_hooks_name_a_store_other_than_the_default(self):
        require_tools("git")
        default = self.sb.mkstore("brain")          # HOME/brain is the default store
        other = self.sb.mkstore("other")
        env = {"HOME": str(self.sb.root), **tclock(DAY)}

        def hook(store, *args):
            r = self.sb.brain(*args, extra={**env, "BRAIN_DIR": str(store)})
            self.assertIn(r.returncode, (0, 1), r.stderr)
            return r.stdout.splitlines()
        for args in (("health", "--no-fetch", "--hook"),
                     ("where", "--hook", "--dir", default / "projects")):
            with self.subTest("the default store is not named", args=args[0]):
                self.assertFalse([ln for ln in hook(default, *args)
                                  if ln.startswith("store:") or "this folder is" in ln])
        with self.subTest("another store is named first"):
            line = f"store: {other.resolve()}"
            self.assertEqual(hook(other, "health", "--no-fetch", "--hook")[0], line)
            self.assertEqual(hook(other, "where", "--hook", "--dir", other / "projects"), [line])
        with self.subTest("where warns from another store's folder"):
            lines = hook(default, "where", "--hook", "--dir", other / "projects")
            self.assertEqual(lines[0], f"this folder is the brain store {other.resolve()}, but "
                                       f"brain works in {default.resolve()}: start with "
                                       f"BRAIN_DIR={other.resolve()}")


if __name__ == "__main__":
    unittest.main()
