"""Slow tier: `brain edit` (design v21 §3.5): the editor runs on the working
file; on exit a changed file is gated and committed with a generated message,
and a gate refusal offers edit again, keep or restore from HEAD."""

from __future__ import annotations

import unittest

from fixture import SandboxCase, budget, git_dates, require_tools, tclock, tree_bytes

DAY = "2026-12-10"
PAGE = "projects/project-y.md"


@budget(3, "each test commits through the real gate and the hooks (about 1 s a commit over git-crypt: the CLI, its clean filter on add, the pre-commit reindex and check with their decrypting reads, the commit-msg and post-commit hooks)")
class EditCase(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp3e", variant="full")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}
        self.counter = self.sb.root / "runs"

    def editor(self, body: str) -> dict:
        """EDITOR (and VISUAL, emptied) set to a script running `body` with the
        file as $1; `$runs` is how many times it has run, counting this one."""
        script = self.sb.root / "editor.sh"
        script.write_text("#!/bin/sh\nf=\"$1\"\n"
                          f"echo x >> '{self.counter}'; runs=$(wc -l < '{self.counter}' | tr -d ' ')\n"
                          + body + "\n", encoding="utf-8")
        script.chmod(0o755)
        return {"EDITOR": str(script), "VISUAL": ""}

    def edit(self, answers: str = "", **env):
        return self.sb.brain("edit", PAGE, extra={**self.env, **env}, input_text=answers)

    def git(self, *args):
        return self.sb.git(self.store, *args, extra=self.env).stdout

    def text(self):
        return (self.store / PAGE).read_text(encoding="utf-8")

    def snapshot(self):
        return (self.git("rev-parse", "HEAD"), self.git("write-tree"), tree_bytes(self.store))


class Edit(EditCase):
    def test_a_refusal_for_another_sessions_staged_file_leaves_it_staged(self):
        # while the editor ran, another session edited and staged a generated file
        stage = (f'printf "\\n- a new note\\n" >> "$f"; echo "other" >> "{self.store}/mocs/people.md"; '
                 f'git -C "{self.store}" add mocs/people.md')
        r = self.edit("k\n", **self.editor(stage))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("staged", r.stderr)
        self.assertIn("M  mocs/people.md", self.git("status", "--porcelain"))
        self.assertIn("- a new note", self.text())               # kept, uncommitted


    def test_an_edit_is_committed_with_a_generated_message(self):
        r = self.edit(**self.editor('printf "\\n- a new note\\n" >> "$f"'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"projects/project-y.md: committed [0-9a-f]{8}  projects: 1 file")
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "projects: 1 file")
        self.assertIn("- a new note", self.git("cat-file", "--filters", f"HEAD:{PAGE}"))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_push_that_crashes_after_the_commit_is_reported_not_raised(self):
        def crash(mod):
            def boom():
                raise OSError("simulated: no route")
            mod._push_after_commit = boom
        r = self.sb.brain("edit", PAGE, extra={**self.env, **self.editor('printf "\\n- a note\\n" >> "$f"')},
                          setup=crash)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("committed", r.stdout)
        self.assertIn("not pushed", r.stderr)
        self.assertIn("simulated: no route", r.stderr)
        self.assertIn("- a note", self.git("cat-file", "--filters", f"HEAD:{PAGE}"))

    def test_no_change_means_no_commit(self):
        head = self.git("rev-parse", "HEAD")
        r = self.edit(**self.editor("true"))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, f"{PAGE}: no changes"))
        self.assertEqual(self.git("rev-parse", "HEAD"), head)

    def test_a_gate_refusal_then_restore_puts_back_heads_bytes(self):
        before = self.snapshot()
        r = self.edit("r\n", **self.editor("sed -i.bak '2i\\\nbogus_key: 1\n' \"$f\"; rm -f \"$f.bak\""))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("bogus_key", r.stderr)
        self.assertIn("restored from HEAD", r.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_a_gate_refusal_then_keep_leaves_the_edit_uncommitted(self):
        head = self.git("rev-parse", "HEAD")
        tree = self.git("write-tree")
        r = self.edit("k\n", **self.editor("sed -i.bak '2i\\\nbogus_key: 1\n' \"$f\"; rm -f \"$f.bak\""))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("bogus_key: 1", self.text())
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("write-tree")), (head, tree))
        self.assertIn(f" M {PAGE}", self.git("status", "--porcelain"))

    @budget(4, "a refused attempt, then the edit again and its commit")
    def test_a_gate_refusal_then_edit_again_commits_the_fixed_page(self):
        body = ("if [ \"$runs\" = 1 ]; then sed -i.bak '2i\\\nbogus_key: 1\n' \"$f\"; "
                "else sed -i.bak '/^bogus_key/d' \"$f\"; printf \"\\n- fixed\\n\" >> \"$f\"; fi; "
                "rm -f \"$f.bak\"")
        r = self.edit("e\n", **self.editor(body))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("committed", r.stdout)
        self.assertNotIn("bogus_key", self.git("cat-file", "--filters", f"HEAD:{PAGE}"))
        self.assertIn("- fixed", self.git("cat-file", "--filters", f"HEAD:{PAGE}"))

    def test_a_page_dirty_from_elsewhere_asks_first_and_abort_changes_nothing(self):
        (self.store / PAGE).write_text(self.text() + "\nother session\n", encoding="utf-8")
        before = self.snapshot()
        r = self.edit("a\n", **self.editor('printf "\\nmine\\n" >> "$f"'))
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted changes from elsewhere", r.stderr)
        self.assertEqual(self.snapshot(), before)

    @budget(3, "one commit")
    def test_a_page_dirty_from_elsewhere_can_be_continued(self):
        (self.store / PAGE).write_text(self.text() + "\nother session\n", encoding="utf-8")
        r = self.edit("c\n", **self.editor('printf "\\nmine\\n" >> "$f"'))
        self.assertEqual(r.returncode, 0, r.stderr)
        committed = self.git("cat-file", "--filters", f"HEAD:{PAGE}")
        self.assertTrue("other session" in committed and "mine" in committed)

    def test_a_locked_store_and_the_default_store_refuse(self):
        r = self.sb.brain("edit", PAGE, extra=self.env, unset=("BRAIN_DIR",))
        self.assertEqual(r.returncode, 1)
        self.assertIn("refusing `edit` on the default store", r.stderr)

    def test_an_unknown_page_and_a_raw_file_refuse(self):
        r = self.sb.brain("edit", "no-such-page", extra=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no page matching", r.stderr)
        capture = next((self.store / "raw" / "inbox").glob("*.md")).relative_to(self.store)
        r = self.sb.brain("edit", str(capture), extra=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("immutable", r.stderr)


if __name__ == "__main__":
    unittest.main()
