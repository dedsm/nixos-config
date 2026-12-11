"""Slow tier: the procedure the manual gives an agent for a conflict, rehearsed by
running the commands of the shipped file exactly as written. The test reads the
fenced blocks of templates/.agents/rules/encryption.md (each block's first line
is its tag), so the manual and the rehearsal cannot drift apart: a rewritten
block that no longer works fails here.

- "Two machines changed the same file": two unlocked clones, the post-commit
  hook's message, then the steps."""

from __future__ import annotations

import re
import shlex
import unittest

from fixture import (SandboxCase, TEMPLATES, budget, git_dates, require_tools, tclock)

RULES = TEMPLATES / ".agents" / "rules"
DAY = "2026-12-09"


def blocks(name: str) -> dict:
    """{tag: script}: the fenced `sh` blocks of a shipped rules file, each tagged by
    its first line (`# tag`)."""
    text = (RULES / name).read_text(encoding="utf-8")
    out = {}
    for body in re.findall(r"(?ms)^```sh\n(.*?)^```$", text):
        tag = re.match(r"# (\w+)\n", body)
        assert tag, f"{name}: a block without a tag: {body[:40]!r}"
        assert tag.group(1) not in out, f"{name}: two blocks tagged {tag.group(1)}"
        out[tag.group(1)] = body
    return out


TWO = blocks("encryption.md")


@budget(20, "two clones commit through the real gate (about 1 s a commit over git-crypt), push to a bare remote, and the manual's blocks resolve the conflict")
class TwoMachinesCase(SandboxCase):
    BRANCH = "main"

    def setUp(self):
        super().setUp()
        require_tools("git", "git-crypt")
        sb = self.sb
        self.a = sb.mkstore("a")
        self.remote = sb.empty_repo(sb.root / "remote.git", bare=True)
        if self.BRANCH != "main":
            sb.git(self.a, "branch", "-m", self.BRANCH)
            sb.git(self.remote, "symbolic-ref", "HEAD", f"refs/heads/{self.BRANCH}")
        sb.git(self.a, "remote", "add", "origin", str(self.remote))
        # the remote's starting point: no P1 run (it has its own tests)
        sb.git(self.a, "push", "-q", "--no-verify", "-u", "origin", self.BRANCH)
        self.b = sb.root / "b"
        r = sb.brain("clone", self.remote, self.b, "--key-file", sb.root / "keys" / "a.key")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for k, v in (("user.name", "t"), ("user.email", "t@example.invalid")):
            sb.git(self.b, "config", k, v)

    def env(self, store, date=DAY):
        return {"BRAIN_DIR": str(store), **tclock(date), **git_dates(date)}

    def brain(self, store, *args):
        r = self.sb.brain(*args, extra=self.env(store))
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def remote_head(self) -> str:
        return self.sb.git(self.remote, "rev-parse", self.BRANCH).stdout.strip()

    def head(self, store) -> str:
        return self.sb.git(store, "rev-parse", "HEAD").stdout.strip()

    def page_on(self, store, slug, entry):
        self.brain(store, "new", "project", slug, "--status", "active")
        return self.brain(store, "commit", "--log", f"{entry} — [[{slug}]]", f"projects/{slug}.md")

    def conflict(self):
        """A pushes first; B commits and the hook stops. The hook's output."""
        self.page_on(self.a, "pa", "A entry")
        self.assertEqual(self.remote_head(), self.head(self.a))
        r = self.page_on(self.b, "pb", "B entry")
        self.assertIn("brain: not pushed — ", r.stderr)
        self.assertIn("changed here and on the remote, and git cannot merge encrypted files.\n"
                      "Follow \"Two machines changed the same file\" in the manual "
                      "(.agents/rules/encryption.md), then push.", r.stderr)
        self.assertEqual(self.sb.git(self.b, "status", "--porcelain").stdout, "")
        return r.stderr

    def run_block(self, tag, path=None):
        # the blocks name the store as $STORE, never a fixed path (the file says to set it first)
        script = f"STORE={shlex.quote(str(self.b))}\n" + TWO[tag]
        if path is not None:
            script = script.replace("<path>", path)
        return self.sb.shell(script, extra=self.env(self.b))

    def sh_ok(self, tag, path=None):
        r = self.run_block(tag, path)
        self.assertEqual(r.returncode, 0, f"{tag}: {r.stdout}{r.stderr}")
        return r

    def stop_at_conflict(self):
        """Step 1: the rebase stops. The conflicted paths."""
        r = self.run_block("rebase")
        self.assertNotEqual(r.returncode, 0)
        unmerged = self.sb.git(self.b, "diff", "--name-only", "--diff-filter=U").stdout.split()
        self.assertTrue(unmerged)
        return sorted(unmerged)

    KIND = {"log.md": "log", "index.md": "generated"}

    def resolve(self, paths):
        for p in paths:
            self.sh_ok("sides", p)
            kind = "log" if p.startswith(("log.md", "log-archive/")) else self.KIND.get(p, "text")
            self.sh_ok(kind, p)
            if kind == "log":
                lost = self.sh_ok("lost", p)
                self.assertEqual(lost.stdout, "", "a line was lost")
            self.sh_ok("stage", p)
        self.sh_ok("clean")
        self.sh_ok("commit")
        self.sh_ok("continue")
        self.sh_ok("push")

    def assert_resolved(self):
        self.assertEqual(self.remote_head(), self.head(self.b))
        self.assertEqual(self.sb.git(self.b, "status", "--porcelain").stdout, "")
        self.assertFalse((self.b / "tmp" / "merge").exists())
        self.assertEqual(self.brain(self.b, "check").returncode, 0)


class TwoMachines(TwoMachinesCase):
    def test_the_steps_as_written_resolve_it_and_push(self):
        self.conflict()
        paths = self.stop_at_conflict()
        self.assertEqual(paths, ["index.md", "log.md"])
        self.resolve(paths)
        self.assert_resolved()
        log = (self.b / "log.md").read_text(encoding="utf-8")
        self.assertIn("A entry", log)
        self.assertIn("B entry", log)
        self.assertLess(log.index("A entry"), log.index("B entry"))     # the remote's first
        for page in ("pa", "pb"):
            self.assertTrue((self.b / "projects" / f"{page}.md").is_file())
        subjects = self.sb.git(self.b, "log", "-2", "--format=%s").stdout.split("\n")[:2]
        self.assertEqual(subjects, ["projects: 1 file, log", "projects: 1 file, log"])

    def test_an_add_add_conflict_on_a_new_log_archive_file_has_an_empty_base(self):
        for store, line in ((self.a, "a-only"), (self.b, "b-only")):
            (store / "log-archive").mkdir(exist_ok=True)
            (store / "log-archive" / "2026.md").write_text(
                f"# Log archive 2026\n\n- 2026-11-0{1 if line == 'a-only' else 2} — {line} entry\n",
                encoding="utf-8")
        self.brain(self.a, "commit", "log-archive/2026.md")
        r = self.brain(self.b, "commit", "log-archive/2026.md")
        self.assertIn("brain: not pushed — log-archive/2026.md changed here", r.stderr)
        paths = self.stop_at_conflict()
        self.assertEqual(paths, ["log-archive/2026.md"])
        self.assertEqual(self.sb.git(self.b, "ls-files", "-u").stdout.count(" 1\t"), 0)
        self.resolve(paths)
        self.assert_resolved()
        text = (self.b / "log-archive" / "2026.md").read_text(encoding="utf-8")
        self.assertIn("a-only entry", text)
        self.assertIn("b-only entry", text)

    def test_the_lost_lines_check_prints_the_line_a_resolution_dropped(self):
        self.conflict()
        self.stop_at_conflict()
        self.sh_ok("sides", "log.md")
        self.sb.shell(f'cd "{self.b}" && cp tmp/merge/2 log.md', extra=self.env(self.b))
        lost = self.sh_ok("lost", "log.md")
        self.assertIn("B entry", lost.stdout)
        self.assertNotIn("A entry", lost.stdout)

    def test_a_marker_left_in_a_page_is_refused_by_the_gate(self):
        for store, who in ((self.a, "A"), (self.b, "B")):
            self.brain(store, "new", "project", "shared", "--status", "active")
            page = store / "projects" / "shared.md"
            page.write_text(page.read_text(encoding="utf-8") + f"{who} wrote this\n",
                            encoding="utf-8")
            r = self.brain(store, "commit", "--log", f"{who} entry — [[shared]]",
                           "projects/shared.md")
        self.assertIn("not pushed", r.stderr)
        paths = self.stop_at_conflict()
        self.assertEqual(paths, ["log.md", "projects/shared.md"])
        for p in paths:
            self.sh_ok("sides", p)
            if p == "projects/shared.md":
                self.run_block("text", p)          # leaves markers; the exit status counts them
            else:
                self.sh_ok("log", p)
            self.sh_ok("stage", p)
        self.assertIn("<<<<<<<", (self.b / "projects" / "shared.md").read_text(encoding="utf-8"))
        self.sh_ok("clean")
        r = self.run_block("commit")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unresolved conflict markers", r.stderr)


class TwoMachinesOnAnotherBranch(TwoMachinesCase):
    """A cloned store need not call its branch `main`: step 1 names the current one."""
    BRANCH = "trunk"

    def test_the_steps_resolve_it_on_a_branch_called_trunk(self):
        self.conflict()
        self.resolve(self.stop_at_conflict())
        self.assert_resolved()
        self.assertEqual(self.sb.git(self.b, "symbolic-ref", "--short", "HEAD").stdout.strip(),
                         "trunk")


if __name__ == "__main__":
    unittest.main()
