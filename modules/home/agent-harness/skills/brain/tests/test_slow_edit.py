"""Slow tier: `brain edit` (design v21 §3.5): the editor runs on the working
file; on exit a changed file is gated and committed with a generated message,
and a gate refusal offers edit again, keep or restore from HEAD. (The default
store's refusal is test_fast_store_flag.py's, a locked or plain store's
test_fast_write_doc.py's.)"""

from __future__ import annotations

import unittest

from fixture import SandboxCase, budget, git_dates, require_tools, tclock, tree_bytes

DAY = "2026-12-10"
PAGE = "projects/project-y.md"
BOGUS = "sed -i.bak '2i\\\nbogus_key: 1\n' \"$f\"; rm -f \"$f.bak\""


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

    def edit(self, answers: str = "", ref: str = PAGE, **env):
        return self.sb.brain("edit", ref, extra={**self.env, **env}, input_text=answers)

    def git(self, *args):
        return self.sb.git(self.store, *args, extra=self.env).stdout

    def text(self):
        return (self.store / PAGE).read_text(encoding="utf-8")

    def snapshot(self):
        return (self.git("rev-parse", "HEAD"), self.git("write-tree"), tree_bytes(self.store),
                self.git("status", "--porcelain"))


class Edit(EditCase):
    @budget(5, "about eight edits on one store, three of them through the gate up to its refusal")
    def test_an_edit_that_is_not_committed_leaves_the_store_as_it_was(self):
        base = self.snapshot()
        page_bytes = (self.store / PAGE).read_bytes()

        def put_back():
            """The page as HEAD has it, nothing staged (after a row that keeps an edit)."""
            self.git("reset", "-q")
            (self.store / PAGE).write_bytes(page_bytes)
            people = self.store / "mocs" / "people.md"
            people.write_bytes(base[2]["mocs/people.md"])

        with self.subTest("no change means no commit"):
            r = self.edit(**self.editor("true"))
            self.assertEqual((r.returncode, r.stdout.strip()), (0, f"{PAGE}: no changes"))
            self.assertEqual(self.snapshot(), base)
        with self.subTest("an unknown page"):
            r = self.edit(ref="no-such-page", **self.editor("true"))
            self.assertEqual(r.returncode, 1)
            self.assertIn("no page matching", r.stderr)
            self.assertEqual(self.snapshot(), base)
        with self.subTest("a raw file is immutable"):
            capture = next((self.store / "raw" / "inbox").glob("*.md")).relative_to(self.store)
            r = self.edit(ref=str(capture), **self.editor('printf "x\\n" >> "$f"'))
            self.assertEqual(r.returncode, 1)
            self.assertIn("immutable", r.stderr)
            self.assertEqual(self.snapshot(), base)
        with self.subTest("a gate refusal, then restore, puts back HEAD's bytes"):
            r = self.edit("r\n", **self.editor(BOGUS))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("bogus_key", r.stderr)
            self.assertIn("restored from HEAD", r.stderr)
            self.assertEqual(self.snapshot(), base)
        with self.subTest("a gate refusal, then keep, leaves the edit uncommitted"):
            r = self.edit("k\n", **self.editor(BOGUS))
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("bogus_key: 1", self.text())
            self.assertEqual((self.git("rev-parse", "HEAD"), self.git("write-tree")), base[:2])
            self.assertEqual(self.git("status", "--porcelain"), f" M {PAGE}\n")
            put_back()
            self.assertEqual(self.snapshot(), base, "put back after keep")
        with self.subTest("a page dirty from elsewhere asks first, and abort changes nothing"):
            (self.store / PAGE).write_text(self.text() + "\nother session\n", encoding="utf-8")
            dirty = self.snapshot()
            r = self.edit("a\n", **self.editor('printf "\\nmine\\n" >> "$f"'))
            self.assertEqual(r.returncode, 1)
            self.assertIn("uncommitted changes from elsewhere", r.stderr)
            self.assertEqual(self.snapshot(), dirty)
            put_back()
        with self.subTest("a refusal for another session's staged file leaves it staged"):
            # while the editor ran, another session edited and staged a generated file
            stage = (f'printf "\\n- a new note\\n" >> "$f"; echo "other" >> "{self.store}/mocs/people.md"; '
                     f'git -C "{self.store}" add mocs/people.md')
            r = self.edit("k\n", **self.editor(stage))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("staged", r.stderr)
            self.assertIn("M  mocs/people.md", self.git("status", "--porcelain"))
            self.assertIn("- a new note", self.text())               # kept, uncommitted
            self.assertEqual(self.git("rev-parse", "HEAD"), base[0])
            put_back()
        self.assertEqual(self.snapshot(), base)

    def test_an_edit_is_committed_and_a_push_that_crashes_is_reported_not_raised(self):
        def crash(mod):
            def boom():
                raise OSError("simulated: no route")
            mod._push_after_commit = boom
        r = self.sb.brain("edit", PAGE, extra={**self.env, **self.editor('printf "\\n- a note\\n" >> "$f"')},
                          setup=crash)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"projects/project-y.md: committed [0-9a-f]{8}  projects: 1 file")
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "projects: 1 file")
        self.assertIn("- a note", self.git("cat-file", "--filters", f"HEAD:{PAGE}"))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIn("not pushed", r.stderr)
        self.assertIn("simulated: no route", r.stderr)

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

    def test_a_page_dirty_from_elsewhere_can_be_continued(self):
        (self.store / PAGE).write_text(self.text() + "\nother session\n", encoding="utf-8")
        r = self.edit("c\n", **self.editor('printf "\\nmine\\n" >> "$f"'))
        self.assertEqual(r.returncode, 0, r.stderr)
        committed = self.git("cat-file", "--filters", f"HEAD:{PAGE}")
        self.assertTrue("other session" in committed and "mine" in committed)


if __name__ == "__main__":
    unittest.main()
