"""Slow tier: store modules on a real, encrypted store (design v21 §5.1): the
module files are ciphertext in HEAD and committed under the `modules` bucket's
generated message, the gate refuses a staged module that does not validate and
names its file, `capture --module --commit` writes the template's line (and
refuses a module it cannot use, changing nothing), a rename and the module
files it rewrites commit together through the gate, and `init` and `sync` never
copy the examples folder into a store."""

from __future__ import annotations

import hashlib
import json
import unittest

import schemacheck
from fixture import SKILL, TEMPLATES, SandboxCase, budget, git_dates, require_tools, tclock, \
    tree_bytes

DAY = "2026-12-10"
HEADER = b"\x00GITCRYPT\x00"
EXAMPLES = TEMPLATES / "examples" / "modules"


@budget(3, "each test commits through the real gate and the hooks (about 1 s a commit over git-crypt)")
class ModuleCase(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp4", variant="full")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, **kw):
        return self.sb.brain(*args, extra=self.env, **kw)

    def git(self, *args, check=True):
        return self.sb.git(self.store, *args, extra=self.env, check=check).stdout

    def examples(self, *names):
        (self.store / "modules").mkdir(exist_ok=True)
        for name in names:
            (self.store / "modules" / f"{name}.toml").write_text(
                (EXAMPLES / f"{name}.toml").read_text(encoding="utf-8"), encoding="utf-8")

    def commit_modules(self, *names):
        self.examples(*names)
        r = self.b("commit", "modules")
        self.assertEqual(r.returncode, 0, r.stderr)

    def snapshot(self):
        return (self.git("rev-parse", "HEAD"), self.git("write-tree"),
                hashlib.sha1(repr(sorted(tree_bytes(self.store).items())).encode()).hexdigest())


class Commit(ModuleCase):
    def test_the_module_files_commit_as_modules_and_are_ciphertext_in_head(self):
        self.commit_modules("decisions", "home-maintenance", "project-board", "reading-list")
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "modules: 4 files")
        blob = self.sb.run(["git", "-C", self.store, "cat-file", "blob",
                            "HEAD:modules/decisions.toml"], text=False, check=True).stdout
        self.assertTrue(blob.startswith(HEADER))
        views = json.loads(self.b("ui", "--json").stdout)["views"]
        self.assertEqual([v["name"] for v in views if v["kind"] == "module"],
                         ["decisions", "home-maintenance", "project-board", "reading-list"])

    def test_the_gate_refuses_a_staged_module_that_does_not_validate(self):
        self.commit_modules("reading-list")
        (self.store / "modules" / "bad.toml").write_text(
            'schema = 1\ntitle = "Bad"\nview = "pie"\n[source]\npages = { kind = "project" }\n',
            encoding="utf-8")
        before = self.snapshot()
        r = self.b("commit", "modules/bad.toml")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('modules/bad.toml:3: view: "pie" is not a view type', r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), before[0])
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "modules: 1 file")
        # the staged tree is what the gate judges: check --staged says the same
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1)
        self.assertIn("modules/bad.toml:3: view:", r.stderr)

    def test_a_template_link_to_a_page_the_commit_removes_is_refused(self):
        self.commit_modules("home-maintenance")
        self.git("rm", "-q", "-f", "areas/example-area.md")
        r = self.b("check", "--staged")
        self.assertEqual(r.returncode, 1)
        self.assertIn("capture.template: [[example-area]] is not a page", r.stderr)


class CaptureModule(ModuleCase):
    def write(self, *argv):
        r = self.b("capture", *argv, "--json")
        doc = json.loads(r.stdout)
        self.assertEqual(schemacheck.check(
            doc, json.loads((SKILL / "schemas" / "brain.write.v1.json").read_text())), [])
        return r.returncode, doc

    def test_the_template_line_is_committed_alone(self):
        self.commit_modules("home-maintenance")
        rc, doc = self.write("call the roofer", "--module", "home-maintenance", "--commit")
        self.assertEqual((rc, doc["ok"]), (0, True))
        (path,) = doc["paths"]
        self.assertRegex(path, r"^raw/inbox/2026-12-10-1200-e-[0-9a-f]{8}\.md$")
        head = self.git("cat-file", "--filters", f"HEAD:{path}")
        self.assertEqual(head, "---\ncaptured: 2026-12-10 12:00\nmodule: home-maintenance\n---\n"
                               "call the roofer (re: [[example-area]])\n")
        self.assertEqual(doc["argv"], ["capture", "--module", "home-maintenance", "--commit"])

    def test_a_module_that_cannot_be_used_is_refused_and_nothing_changes(self):
        self.commit_modules("reading-list")
        for argv, code, says in (
                (["--module", "nothing"], "not_found", "no module 'nothing'"),
                (["--module", "reading-list"], "invalid", "has no [capture] template"),
                (["--module", "reading-list", "--about", "project-x"], "invalid",
                 "give --about or --module, not both")):
            with self.subTest(argv=argv):
                before = self.snapshot()
                rc, doc = self.write("mine", *argv, "--commit")
                self.assertEqual((rc, doc["ok"], doc["refusal"]["code"]), (1, False, code))
                self.assertIn(says, doc["refusal"]["message"])
                self.assertEqual(self.snapshot(), before)


class Rename(ModuleCase):
    def test_a_rename_and_the_module_files_it_rewrites_commit_together(self):
        (self.store / "modules").mkdir()
        (self.store / "modules" / "board.toml").write_text(
            'schema = 1\nview = "board"\n[source]\npages = { under = "example-goal" }\n'
            '[fields]\ngroup = "status"\n[capture]\ntemplate = "{text} (re: [[example-goal]])"\n',
            encoding="utf-8")
        r = self.b("commit", "modules")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.b("mv", "example-goal", "goals/renamed-goal")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("modules/board.toml", r.stdout)
        changed = [ln[3:] for ln in self.git("status", "--porcelain").splitlines()]
        self.assertIn("modules/board.toml", changed)
        r = self.b("commit", "--paths-from-stdin", input_text="\0".join(changed) + "\0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("status", "--porcelain"), "")
        text = self.git("cat-file", "--filters", "HEAD:modules/board.toml")
        self.assertIn('under = "renamed-goal"', text)
        self.assertIn("[[renamed-goal]]", text)
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)


class Examples(ModuleCase):
    def test_init_and_sync_never_copy_the_examples_folder_into_a_store(self):
        self.assertFalse((self.store / "examples").exists())
        r = self.b("sync", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("examples", r.stdout)
        self.assertTrue((TEMPLATES / "examples" / "modules" / "reading-list.toml").is_file())


if __name__ == "__main__":
    unittest.main()
