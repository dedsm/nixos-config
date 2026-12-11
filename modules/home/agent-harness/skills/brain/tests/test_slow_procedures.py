"""Slow tier: the two procedures the manual gives an agent, rehearsed by running
the commands of the shipped files exactly as written. The test reads the fenced
blocks of templates/.agents/rules/moving-a-store.md and encryption.md (each
block's first line is its tag), so the manual and the rehearsal cannot drift
apart: a rewritten block that no longer works fails here.

- "Moving a store": a plain (v19-like) store with pages, a binary capture, a
  readable series with two meetings, an ignored draft and a remote, moved by
  the steps into a new encrypted store, with every check of steps 4, 6 and 7;
  and a store with nothing to rename, under the rollout's names (`brain-v19`
  moved into `brain`, a prefix of it).
- "Two machines changed the same file": two unlocked clones, the post-commit
  hook's message, then the steps."""

from __future__ import annotations

import re
import shlex
import unittest

from fixture import (SandboxCase, TEMPLATES, budget, git_dates, require_tools, tclock)
from workload import fm

RULES = TEMPLATES / ".agents" / "rules"
DAY = "2026-12-09"
SERIES_OLD = "1on1-pat-doe"             # a readable stem: what a v19 store would hold
SERIES_NEW = "n-0000a1"                 # the series the `series` fixture variant holds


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


MOVE = blocks("moving-a-store.md")
TWO = blocks("encryption.md")


@budget(20, "each test builds an old store, copies and commits a store through the real gate (about 1 s a commit over git-crypt) and runs the manual's blocks in shells")
class MovingAStoreCase(SandboxCase):
    """An old plain store at <root>/OLD and the new store's path, <root>/NEW.
    SERIES: the old store holds a readable 1:1 series, which the move renames."""
    OLD, NEW, SERIES = "old", "new", True

    def setUp(self):
        super().setUp()
        require_tools("git", "git-crypt")
        sb = self.sb
        src = sb.mkstore("src", variant="series")          # pages made by the CLI, encrypted
        self.old = old = sb.mkstore(self.OLD, plain=True)  # writers refuse here: copy files in
        for relp in ("areas/example-area.md", "resources/pat-doe.md"):
            (old / relp).write_text((src / relp).read_text(encoding="utf-8"), encoding="utf-8")
        if self.SERIES:
            series = (src / f"resources/{SERIES_NEW}.md").read_text(encoding="utf-8")
            meeting = (src / f"resources/{SERIES_NEW}/2026-12-02-{SERIES_NEW}.md").read_text(
                encoding="utf-8")
            (old / "resources" / SERIES_OLD).mkdir()
            (old / f"resources/{SERIES_OLD}.md").write_text(
                series.replace(SERIES_NEW, SERIES_OLD), encoding="utf-8")
            for day in ("2026-12-02", "2026-12-09"):
                text = meeting.replace(SERIES_NEW, SERIES_OLD).replace("2026-12-02", day)
                if day == "2026-12-09":             # the open topic, carried as `meet` does
                    text = text.replace("- [ ] carry me", "- [ ] ↩ 2026-12-02#5e2a5d — carry me")
                (old / f"resources/{SERIES_OLD}/{day}-{SERIES_OLD}.md").write_text(
                    text, encoding="utf-8")
        (old / "raw" / "2026-11-10-plan.pdf").write_bytes(b"%PDF-1.4\0\1\2binary")
        for keep in old.rglob(".gitkeep"):                 # what a v19 store holds: empty
            keep.write_bytes(b"")
        sb.git(old, "add", "-A")
        sb.git(old, "commit", "-qm", "store: 8 files")     # a plain store has no hooks
        (old / "tmp").mkdir()
        (old / "tmp" / "d.md").write_text("draft\n", encoding="utf-8")   # ignored: left behind
        self.oldremote = sb.empty_repo(sb.root / "oldremote.git", bare=True)
        sb.git(old, "remote", "add", "origin", str(self.oldremote))
        sb.git(old, "push", "-q", "origin", "main")
        self.old_head = sb.git(old, "rev-parse", "HEAD").stdout
        self.new = sb.root / self.NEW
        self.env = {"BRAIN_DIR": str(self.new), **tclock(DAY), **git_dates(DAY)}

    # -- the steps ------------------------------------------------------------

    def sh(self, script: str):
        return self.sb.shell(script, extra=self.env)

    def block(self, tag: str):
        return self.sh(MOVE[tag].replace("<old>", str(self.old)).replace("<new>", str(self.new)))

    def brain(self, *args):
        return self.sb.brain(*args, extra=self.env)

    def step2(self):
        r = self.brain("init", self.new, "--no-gpg")
        self.assertEqual(r.returncode, 0, r.stderr)
        for k, v in (("user.name", "t"), ("user.email", "t@example.invalid")):
            self.sb.git(self.new, "config", k, v)

    def step3(self):
        r = self.block("copy")
        self.assertEqual(r.returncode, 0, r.stderr)

    def steps_5_to_7(self):
        """Normalize, rename what `check` names, reindex, the root commit, and
        step 7's checks but the path comparison. The `renamed` lines of mv.out."""
        self.assertEqual(self.brain("normalize").returncode, 0)
        r = self.brain("check")
        stem = f"resources/{SERIES_OLD}.md: a sensitive page needs a neutral ID"
        self.assertEqual(r.stderr.count(stem) + r.stdout.count(stem), int(self.SERIES),
                         r.stdout + r.stderr)
        if self.SERIES:
            self.assertEqual(r.returncode, 1)
            mv = self.sh(f'brain mv {SERIES_OLD} --neutral >> "{self.new}/tmp/mv.out"')
            self.assertEqual(mv.returncode, 0, mv.stderr)
        mv_out = (self.new / "tmp" / "mv.out").read_text(encoding="utf-8")
        renamed = re.findall(r"^renamed (\S+) → (resources/n-[0-9a-hjkmnp-tv-z]{6}\S*)$", mv_out,
                             re.M)
        self.assertEqual(self.brain("reindex").returncode, 0)
        r = self.brain("check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.block("commit")                                                  # step 6
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.sb.git(self.new, "rev-list", "--count", "HEAD").stdout.strip(), "1")
        self.assertRegex(self.sb.git(self.new, "log", "-1", "--format=%s").stdout,
                         r"(^|; )store: [0-9]+ files")
        r = self.brain("encrypt", "--status", "--deep")                           # step 7
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.sb.git(self.new, "status", "--porcelain",
                                     "--untracked-files=all").stdout, "")
        self.assertEqual(self.brain("check").returncode, 0)
        r = self.sh(f'diff -r -x .gitkeep "{self.old}/raw" "{self.new}/raw"')
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(self.sb.git(self.old, "rev-parse", "HEAD").stdout, self.old_head)
        self.assertEqual(self.sb.git(self.old, "status", "--porcelain").stdout, "")
        return renamed

class MovingAStore(MovingAStoreCase):
    def test_step_3_copies_the_old_head_and_leaves_the_news_own_files(self):
        self.step2()
        self.step3()
        listed = (self.new / "tmp" / "copy.list").read_text(encoding="utf-8").split("\n")
        self.assertTrue({"areas", "resources", "raw", "log.md", "mocs"} <= set(listed), listed)
        for own in (".gitattributes", ".gitignore", ".git-crypt", ".brain-version", "AGENTS.md",
                    "CLAUDE.md", ".agents", "index.md", "brain.toml"):
            self.assertNotIn(own, listed)
        self.assertFalse((self.new / "tmp" / "d.md").exists())      # ignored: left behind
        self.assertEqual((self.new / "raw" / "2026-11-10-plan.pdf").read_bytes(),
                         (self.old / "raw" / "2026-11-10-plan.pdf").read_bytes())
        r = self.block("check")
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)    # grep -v finds nothing

    def test_step_4_prints_a_line_for_a_truncated_copy(self):
        self.step2()
        self.step3()
        target = self.new / "areas" / "example-area.md"
        target.write_bytes(target.read_bytes()[:20])
        r = self.block("check")
        self.assertIn(f"diff -r {self.old}/areas/example-area.md {self.new}/areas/example-area.md",
                      r.stdout)

    def test_step_4_prints_a_line_for_an_ignored_cache_inside_a_copied_entry(self):
        (self.old / "resources" / "__pycache__").mkdir()
        (self.old / "resources" / "__pycache__" / "x.pyc").write_bytes(b"\0")
        self.step2()
        self.step3()
        r = self.block("check")
        self.assertIn("!! resources/__pycache__/", r.stdout)

    def test_the_whole_procedure_ends_with_one_root_commit_and_every_check_passing(self):
        self.step2()
        self.step3()
        self.assertEqual(self.block("check").stdout, "")                         # step 4
        renamed = self.steps_5_to_7()
        self.assertEqual([old for old, _ in renamed],
                         [f"resources/{SERIES_OLD}.md",
                          f"resources/{SERIES_OLD}/2026-12-02-{SERIES_OLD}.md",
                          f"resources/{SERIES_OLD}/2026-12-09-{SERIES_OLD}.md"])
        r = self.block("renamed")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        listed = (self.new / "tmp" / "renamed.list").read_text(encoding="utf-8").split("\n")
        self.assertEqual(sorted(x for x in listed if x), sorted(old for old, _ in renamed))
        self.assertEqual(self.sb.git(self.new, "ls-tree", "-r", "--name-only", "HEAD").stdout
                         .count("tmp/"), 0)
        r = self.sh(f'git -C "{self.new}" cat-file blob HEAD:raw/2026-11-10-plan.pdf | grep -c PDF || true')
        self.assertEqual(r.stdout.strip(), "0")            # ciphertext in git
        # step 8: the remotes
        self.sb.git(self.old, "remote", "remove", "origin")
        newremote = self.sb.empty_repo(self.sb.root / "newremote.git", bare=True)
        self.sb.git(self.new, "remote", "add", "origin", str(newremote))
        r = self.sb.git(self.new, "push", "-q", "-u", "origin", "main", extra=self.env, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_step_7_lists_what_a_missing_rename_line_would_hide(self):
        """The path comparison prints exactly the paths `mv` did not account for."""
        self.step2()
        self.step3()
        self.brain("normalize")
        self.sh(f'brain mv {SERIES_OLD} --neutral >> "{self.new}/tmp/mv.out"')
        self.brain("reindex")
        self.block("commit")
        (self.new / "tmp" / "mv.out").write_text("", encoding="utf-8")        # lose the record
        r = self.block("renamed")
        lines = [ln for ln in r.stdout.split("\n") if ln.startswith("< ")]
        self.assertEqual(len(lines), 3, r.stdout)
        for p in (f"resources/{SERIES_OLD}.md", f"resources/{SERIES_OLD}/2026-12-02-{SERIES_OLD}.md",
                  f"resources/{SERIES_OLD}/2026-12-09-{SERIES_OLD}.md"):
            self.assertIn(f"< {p}", r.stdout)


class MovingAStoreAsTheRolloutNamesThem(MovingAStoreCase):
    """The rollout's names, where the new store's path is a prefix of the old
    one's (`brain` and `brain-v19`), and a v19 store with no sensitive page, so
    nothing is renamed."""
    OLD, NEW, SERIES = "brain-v19", "brain", False

    def test_step_4_prints_a_line_for_a_deleted_copy(self):
        self.step2()
        self.step3()
        (self.new / "resources" / "pat-doe.md").unlink()
        r = self.block("check")
        self.assertIn(f"Only in {self.old}/resources: pat-doe.md", r.stdout)

    def test_a_move_that_renames_nothing_passes_every_check_silently(self):
        self.step2()
        self.step3()
        self.assertEqual(self.block("check").stdout, "")                         # step 4
        self.assertEqual(self.steps_5_to_7(), [])
        r = self.block("renamed")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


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
        sb.git(self.a, "push", "-q", "-u", "origin", self.BRANCH)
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
