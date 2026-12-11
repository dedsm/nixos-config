"""Slow tier: the hooks the CLI installs (`brain hooks`), the `hooks` check, and
the ported post-commit auto-push against a bare remote."""

from __future__ import annotations

import os
import stat
import unittest
from pathlib import Path

from fixture import SandboxCase, budget, git_dates, load_brain, quiet, require_tools, tclock

DAY = "2026-12-09"
GATE = "commit gate not installed: run `brain hooks --install`"


@budget(3, "a test commits through the real gate and the hooks (about 1 s a commit over git-crypt: the CLI, its clean filter on add, the pre-commit reindex and check with their decrypting reads, the commit-msg and post-commit hooks), and pushes to a bare remote")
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

    def hooks_path(self) -> str:
        out = self.git("rev-parse", "--git-path", "hooks").stdout.strip()
        return os.path.realpath(os.path.join(self.store, out))


class Install(HookCase):
    def test_install_writes_executable_shims_with_markers(self):
        for name in ("pre-commit", "post-commit"):
            f = self.hooks / name
            self.assertTrue(f.is_file(), name)
            self.assertTrue(f.stat().st_mode & stat.S_IXUSR, name)
            lines = f.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "#!/bin/sh")
            self.assertEqual(lines[1], f"# brain-hook {name} v1")
            self.assertIn(f"hook {name}", lines[2])

    def test_local_hookspath_is_the_absolute_hooks_directory(self):
        got = self.git("config", "--local", "--get", "core.hooksPath").stdout.strip()
        self.assertEqual(os.path.realpath(got), os.path.realpath(self.hooks))
        self.assertTrue(os.path.isabs(got))

    def test_install_is_idempotent(self):
        before = {n: (self.hooks / n).read_bytes() for n in ("pre-commit", "post-commit")}
        self.ok("hooks", "--install")
        self.ok("hooks", "--install")
        self.assertEqual(before, {n: (self.hooks / n).read_bytes()
                                  for n in ("pre-commit", "post-commit")})
        self.ok("hooks", "--check")

    def test_install_repairs_a_broken_hook(self):
        (self.hooks / "pre-commit").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.assertEqual(self.b("hooks", "--check").returncode, 1)
        self.ok("hooks", "--install")
        self.ok("hooks", "--check")
        self.assertIn("# brain-hook pre-commit v1", (self.hooks / "pre-commit").read_text())

    def test_a_global_hookspath_does_not_divert_the_hooks(self):
        elsewhere = self.sb.root / "elsewhere-hooks"
        elsewhere.mkdir()
        gitconfig = self.sb.env["GIT_CONFIG_GLOBAL"]
        self.sb.run(["git", "config", "--file", gitconfig, "core.hooksPath", elsewhere],
                    check=True)
        self.assertEqual(self.hooks_path(), os.path.realpath(self.hooks))
        self.ok("hooks", "--check")
        # and the gate really runs: a page that fails the schema is refused
        bad = self.store / "projects" / "bad.md"
        bad.write_text("---\ntitle: Bad\nkind: project\nstatus: sideways\n---\n", encoding="utf-8")
        self.git("add", "projects/bad.md")
        r = self.sb.git(self.store, "commit", "-qm", "projects: 1 file", extra=self.env, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("error:", r.stderr)

    def test_install_without_a_git_store_fails(self):
        r = self.b("hooks", "--install", extra={"BRAIN_DIR": str(self.sb.root / "nope")})
        self.assertEqual(r.returncode, 1)
        self.assertIn("is not a git repository", r.stderr)


class Init(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.dest = self.sb.root / "fresh"
        self.env = {"BRAIN_DIR": str(self.sb.root / "unused"), **tclock(DAY)}
        # init.defaultBranch=master in the isolated global config: init must still say main
        self.sb.run(["git", "config", "--file", self.sb.env["GIT_CONFIG_GLOBAL"],
                     "init.defaultBranch", "master"], check=True)

    def test_init_scaffolds_a_store_with_hooks_and_no_commit(self):
        r = self.sb.brain("init", str(self.dest), "--no-gpg", extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        branch = self.sb.git(self.dest, "symbolic-ref", "--short", "HEAD").stdout.strip()
        self.assertEqual(branch, "main")
        self.assertEqual(self.sb.git(self.dest, "rev-list", "--all", "--count").stdout.strip(), "0")
        self.assertEqual((self.dest / ".brain-version").read_text(encoding="utf-8").strip(),
                         str(load_brain().TEMPLATE_VERSION))
        self.assertNotIn("1970-01-01", (self.dest / "index.md").read_text(encoding="utf-8"))
        r = self.sb.brain("hooks", "--check", extra={**self.env, "BRAIN_DIR": str(self.dest)})
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_init_refuses_a_non_empty_directory(self):
        self.dest.mkdir()
        (self.dest / "x").write_text("x", encoding="utf-8")
        r = self.sb.brain("init", str(self.dest), extra=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("is not empty", r.stderr)


class Check(HookCase):
    def problems(self) -> str:
        r = self.b("hooks", "--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def test_missing_file(self):
        (self.hooks / "post-commit").unlink()
        self.assertIn("post-commit: missing", self.problems())

    def test_missing_marker(self):
        (self.hooks / "pre-commit").write_text("#!/bin/sh\nexec true\n", encoding="utf-8")
        (self.hooks / "pre-commit").chmod(0o755)
        self.assertIn("pre-commit: no `# brain-hook pre-commit v1` marker", self.problems())

    def test_not_executable(self):
        (self.hooks / "pre-commit").chmod(0o644)
        self.assertIn("pre-commit: not executable", self.problems())

    def test_shim_target_gone(self):
        f = self.hooks / "pre-commit"
        f.write_text('#!/bin/sh\n# brain-hook pre-commit v1\n'
                     'exec /nonexistent/brain hook pre-commit "$@"\n', encoding="utf-8")
        self.assertIn("pre-commit: /nonexistent/brain does not exist", self.problems())

    def test_hooks_path_not_the_stores_directory(self):
        elsewhere = self.sb.root / "elsewhere-hooks"
        elsewhere.mkdir()
        self.git("config", "--local", "core.hooksPath", str(elsewhere))
        self.assertIn("core.hooksPath", self.problems())
        # a global one with the local value removed
        self.git("config", "--local", "--unset", "core.hooksPath")
        self.sb.run(["git", "config", "--file", self.sb.env["GIT_CONFIG_GLOBAL"],
                     "core.hooksPath", elsewhere], check=True)
        self.assertIn("core.hooksPath", self.problems())

    def test_check_passes_when_installed(self):
        r = self.ok("hooks", "--check")
        self.assertEqual(quiet(r.stderr), "")

    def test_brain_commit_refuses_without_hooks(self):
        self.ok("new", "project", "p0")
        (self.hooks / "pre-commit").chmod(0o644)
        n = self.git("rev-list", "--count", "HEAD").stdout
        r = self.b("commit", "projects/p0.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn(GATE, r.stderr)
        self.assertEqual(self.git("rev-list", "--count", "HEAD").stdout, n)
        self.ok("hooks", "--install")
        self.ok("commit", "projects/p0.md")

    def test_health_raises_the_hooks_token(self):
        r = self.b("health", "--no-fetch")
        self.assertNotIn("hooks", r.stdout)
        (self.hooks / "pre-commit").chmod(0o644)
        r = self.b("health", "--no-fetch")
        self.assertEqual(r.returncode, 1)
        self.assertIn("brain hooks --install", r.stdout)


class PreCommit(HookCase):
    def test_pre_commit_regenerates_the_index_from_the_staged_tree(self):
        self.ok("new", "project", "p1", "--status", "active")
        self.ok("commit", "projects/p1.md")
        self.assertIn("[[p1]]", self.git("show", "--textconv", "HEAD:index.md").stdout)

    def test_unknown_hook_name(self):
        r = self.b("hook", "post-merge")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown hook", r.stderr)

    def test_hook_uses_the_repository_it_runs_in(self):
        other = self.sb.root / "other"
        other.mkdir()
        r = self.b("hook", "pre-commit", extra={"BRAIN_DIR": str(other)}, cwd=self.store)
        self.assertEqual(r.returncode, 0, r.stderr)


class PreCommitWithoutItsReindex(HookCase):
    """A reindex that raises is not the gate's verdict: the hook still judges
    the staged tree (and says nothing about the reindex)."""

    def pre_commit(self):
        def setup(b):
            def raiser():
                raise RuntimeError("simulated reindex failure")
            b._reindex_staged = raiser
        return self.sb.brain("hook", "pre-commit", extra=self.env, cwd=self.store, setup=setup)

    def test_a_bad_staged_page_is_still_refused(self):
        (self.store / "projects" / "bad.md").write_text(
            "---\ntitle: Bad\nkind: project\nstatus: sideways\n---\n", encoding="utf-8")
        self.git("add", "projects/bad.md")
        r = self.pre_commit()
        self.assertEqual(r.returncode, 1)
        self.assertIn("error: projects/bad.md: status 'sideways' not in", r.stderr)
        self.assertNotIn("simulated", r.stdout + r.stderr)

    def test_a_good_staged_page_still_passes(self):
        self.ok("new", "project", "p1")
        self.git("add", "projects/p1.md")
        r = self.pre_commit()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("simulated", r.stdout + r.stderr)
        # the reindex did not run: index.md is not staged
        self.assertEqual(self.git("diff", "--cached", "--name-only").stdout, "projects/p1.md\n")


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

    def other_clone(self) -> Path:
        clone = self.sb.root / "clone"
        self.sb.run(["git", "clone", "-q", self.remote, clone], check=True)
        for k, v in (("user.name", "o"), ("user.email", "o@example.invalid")):
            self.sb.git(clone, "config", k, v)
        return clone

    def push_from_clone(self, name: str):
        clone = self.other_clone()
        (clone / "resources").mkdir(exist_ok=True)
        (clone / "resources" / f"{name}.md").write_text(
            f"---\ntitle: {name}\nkind: resource\nstatus: active\ncreated: {DAY}\n"
            f"updated: {DAY}\nowner: me\n---\n", encoding="utf-8")
        for cmd in (["add", "-A"], ["commit", "-qm", "resources: 1 file"], ["push", "-q", "origin", "main"]):
            self.sb.git(clone, *cmd)

    def test_a_plain_push(self):
        self.ok("new", "project", "p1", "--status", "active")
        self.ok("commit", "projects/p1.md")
        self.assertEqual(self.remote_head(), self.head())

    def test_no_origin_does_nothing(self):
        self.git("remote", "remove", "origin")
        self.ok("new", "project", "p1")
        r = self.ok("commit", "projects/p1.md")
        self.assertEqual(quiet(r.stderr), "")

    def test_a_moved_remote_is_rebased_over_and_pushed(self):
        self.push_from_clone("theirs")
        self.ok("new", "project", "p1", "--status", "active")
        r = self.ok("commit", "projects/p1.md")
        self.assertIn("remote had moved", r.stderr)
        self.assertEqual(self.remote_head(), self.head())
        self.assertTrue((self.store / "resources" / "theirs.md").is_file())
        self.assertEqual(self.git("log", "--format=%s", "-2").stdout.split("\n")[:2],
                         ["projects: 1 file", "resources: 1 file"])

    def test_a_moved_remote_with_other_uncommitted_changes_is_left_unpushed(self):
        self.push_from_clone("theirs")
        # another session's unsaved edit to a tracked file
        (self.store / "README.md").write_text("another session's edit\n", encoding="utf-8")
        self.ok("new", "project", "p1", "--status", "active")
        r = self.ok("commit", "projects/p1.md")
        self.assertIn("not pushed", r.stderr)
        self.assertNotEqual(self.remote_head(), self.head())
        self.assertEqual((self.store / "README.md").read_text(encoding="utf-8"),
                         "another session's edit\n")

    def test_a_conflicting_remote_aborts_the_rebase_with_the_hint(self):
        self.push_from_clone("theirs")
        # the same path, different content, on this side
        (self.store / "resources").mkdir(exist_ok=True)
        (self.store / "resources" / "theirs.md").write_text(
            f"---\ntitle: mine\nkind: resource\nstatus: active\ncreated: {DAY}\n"
            f"updated: {DAY}\nowner: me\n---\nmine\n", encoding="utf-8")
        r = self.ok("commit", "resources/theirs.md")
        self.assertIn("brain: not pushed — resources/theirs.md changed here and on the remote, "
                      "and git cannot merge encrypted files.\nFollow \"Two machines changed the "
                      "same file\" in the manual (.agents/rules/encryption.md), then push.",
                      r.stderr)
        self.assertEqual(self.git("status", "--porcelain").stdout, "")
        self.assertFalse((self.store / ".git" / "rebase-merge").exists())
        self.assertNotEqual(self.remote_head(), self.head())

    def test_push_stderr_is_not_discarded(self):
        # a remote that refuses every push, with a hook that says why
        (self.remote / "hooks").mkdir(exist_ok=True)
        refuse = self.remote / "hooks" / "pre-receive"
        refuse.write_text("#!/bin/sh\necho 'refused: for a test' >&2\nexit 1\n", encoding="utf-8")
        refuse.chmod(0o755)
        self.ok("new", "project", "p1", "--status", "active")
        r = self.ok("commit", "projects/p1.md")
        self.assertIn("refused: for a test", r.stderr)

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

    def test_a_detached_head_pushes_nothing(self):
        self.ok("new", "project", "p1", "--status", "active")
        self.git("add", "projects/p1.md")
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "projects: 1 file")
        remote = self.remote_head()
        self.git("checkout", "-q", "--detach")
        r, started = self.post_commit_inproc()
        self.assertEqual((r.returncode, r.stdout, quiet(r.stderr)), (0, "", ""))
        self.assertEqual(self.remote_head(), remote)               # nothing pushed
        self.assertNotEqual(self.remote_head(), self.head())
        self.assertEqual(started, [["activity", "--warm"]])        # only the warm
        self.git("checkout", "-q", "main")
        r, _ = self.post_commit_inproc()                            # on a branch it pushes
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.remote_head(), self.head())

    def test_the_hook_never_force_pushes(self):
        text = (Path(__file__).resolve().parent.parent / "brain.py").read_text(encoding="utf-8")
        self.assertNotIn("--force", text.split("def _hook_post_commit")[1].split("\ndef ")[0])


class SessionHooksNameTheStore(SandboxCase):
    """The SessionStart texts name the store they work in (design v21 §2.6,
    §8.2): `health --hook` and `where --hook` add `store: <path>` for a store
    other than the default and stay silent about the default; `where --hook`
    warns from inside another brain store's folder, not from its own."""

    def setUp(self):
        super().setUp()
        require_tools("git")
        self.home = self.sb.root                  # HOME/brain is the default store
        self.default = self.sb.mkstore("brain")
        self.other = self.sb.mkstore("other")
        self.env = {"HOME": str(self.home), **tclock(DAY)}

    def hook(self, store, *args):
        r = self.sb.brain(*args, extra={**self.env, "BRAIN_DIR": str(store)})
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return r.stdout.splitlines()

    def test_the_default_store_is_not_named(self):
        for args in (("health", "--no-fetch", "--hook"),
                     ("where", "--hook", "--dir", self.default / "projects")):
            with self.subTest(args=args):
                self.assertFalse([ln for ln in self.hook(self.default, *args)
                                  if ln.startswith("store:") or "this folder is" in ln])

    def test_another_store_is_named_first(self):
        line = f"store: {self.other.resolve()}"
        self.assertEqual(self.hook(self.other, "health", "--no-fetch", "--hook")[0], line)
        self.assertEqual(self.hook(self.other, "where", "--hook", "--dir",
                                   self.other / "projects"), [line])

    def test_where_warns_from_another_stores_folder(self):
        lines = self.hook(self.default, "where", "--hook", "--dir", self.other / "projects")
        self.assertEqual(lines[0], f"this folder is the brain store {self.other.resolve()}, but "
                                   f"brain works in {self.default.resolve()}: start with "
                                   f"BRAIN_DIR={self.other.resolve()}")


if __name__ == "__main__":
    unittest.main()
