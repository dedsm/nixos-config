"""Slow tier: the config layer and the field checks as the gate sees them, against
real git history (staged blobs against working files, staged deletions, sync)."""

from __future__ import annotations

import json
import unittest

from fixture import SandboxCase, budget, git_dates, load_brain, quiet, require_tools, tclock

DAY = "2026-12-09"


def page(title="T", kind="project", status="active", extra="", tags=None):
    lines = [f"title: {title}", f"kind: {kind}", f"status: {status}", "owner: me",
             "created: 2026-12-01", "updated: 2026-12-01"]
    if status == "active":
        lines.append("started: 2026-12-01")
    if tags:
        lines.append(f"tags: [{', '.join(tags)}]")
    return "---\n" + "\n".join(lines) + "\n" + extra + "---\n\n# " + title + "\n"


@budget(2.5, "a test commits through the real gate and both hooks (about 0.5 s a commit: the CLI, the pre-commit reindex and check, the post-commit shim), or syncs (up to two commits)")
class StoreCase(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp3")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, extra=None):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})})

    def ok(self, *args):
        r = self.b(*args)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def git(self, *args, check=True):
        return self.sb.git(self.store, *args, extra=self.env, check=check)

    def put(self, rel, text):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def stage(self, rel, text):
        self.put(rel, text)
        self.git("add", rel)

    def staged_check(self):
        r = self.b("check", "--staged")
        return r.returncode, quiet(r.stderr)


class StagedConfig(StoreCase):
    def test_the_staged_blob_is_judged_not_the_working_file(self):
        self.stage("brain.toml", "[quiet]\nordinary = 10\n")
        self.put("brain.toml", "oops = [\n")                     # the working file is broken
        self.assertEqual(self.staged_check()[0], 0)
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(quiet(r.stderr).count("brain.toml:1:9: "), 1)

    def test_an_invalid_staged_blob_fails_the_gate_with_its_key(self):
        self.stage("brain.toml", "[limits.focus]\nmax = true\n")
        self.put("brain.toml", "")                               # a fixed working copy does not help
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertEqual(err.count("limits.focus.max: expected integer"), 1)

    def test_ui_errors_fail_the_gate_with_their_key(self):
        """[ui] (v21): an always-on view hidden, one id in show and hide, an
        unknown view id: each refuses the commit, named."""
        for text, needle in (('[ui]\nhide = ["inbox"]\n', 'ui.hide: "inbox" is always shown'),
                             ('[ui]\nshow = ["people"]\nhide = ["people"]\n',
                              'ui.show: "people" is in both ui.show and ui.hide'),
                             ('[ui]\norder = ["calendar"]\n', 'item "calendar" is not a view')):
            with self.subTest(text=text):
                self.stage("brain.toml", text)
                code, err = self.staged_check()
                self.assertEqual(code, 1)
                self.assertEqual(err.count(needle), 1, err)

    def test_unknown_table_suggestion_in_the_gate(self):
        self.stage("brain.toml", "[limit.focus]\nmax = 2\n")
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertEqual(err.count("did you mean 'limits'"), 1)

    def test_a_staged_deletion_means_no_config(self):
        self.git("rm", "-q", "brain.toml")
        self.assertEqual(self.staged_check()[0], 0)

    def test_a_staged_deletion_ignores_a_broken_working_file(self):
        self.git("rm", "-q", "--cached", "brain.toml")
        self.put("brain.toml", "oops = [\n")
        self.assertEqual(self.staged_check()[0], 0)

    def test_check_with_explicit_paths_still_judges_the_config(self):
        self.put("brain.toml", "[quiet]\nfocus = -1\n")
        self.put("projects/p1.md", page())
        r = self.b("check", "projects/p1.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("quiet.focus: must be between 0 and 365", r.stderr)

    def test_the_hook_refuses_a_commit_of_an_invalid_config(self):
        self.put("brain.toml", "[quiet]\nfocus = true\n")
        n = self.git("rev-list", "--count", "HEAD").stdout
        r = self.b("commit", "brain.toml")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("quiet.focus: expected integer", r.stderr)
        self.assertEqual(self.git("rev-list", "--count", "HEAD").stdout, n)

    def test_a_valid_config_commits_under_the_store_bucket(self):
        self.put("brain.toml", "[quiet]\nordinary = 10\n")
        self.ok("commit", "brain.toml")
        self.assertEqual(self.git("log", "-1", "--format=%s").stdout.strip(), "store: 1 file")

    def test_local_toml_problems_never_block_a_commit(self):
        import pathlib
        cfg = pathlib.Path(self.sb.env["XDG_CONFIG_HOME"]) / "brain"
        cfg.mkdir(parents=True)
        (cfg / "local.toml").write_text(
            f'[stores."{self.store}".limits.focus]\nmax = 1\n', encoding="utf-8")
        self.put("projects/p1.md", page())
        self.ok("commit", "projects/p1.md")
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: local.toml: limits.focus.max: not a machine key", r.stderr)
        h = json.loads(self.b("health", "--no-fetch", "--json").stdout)
        self.assertIn("config", [i["key"] for i in h["issues"]])

    def test_an_untracked_or_ignored_brain_toml_warns(self):
        self.git("rm", "-q", "--cached", "brain.toml")
        self.git("commit", "-qm", "store: 1 file")
        r = self.b("check")
        self.assertEqual(r.returncode, 0)
        self.assertIn("warning: brain.toml: untracked", r.stderr)
        self.put(".gitignore", self.store.joinpath(".gitignore").read_text(encoding="utf-8")
                 + "\nbrain.toml\n")
        self.assertIn("warning: brain.toml: ignored by .gitignore", self.b("check").stderr)

    def test_health_names_the_config(self):
        self.put("brain.toml", "[quiet]\nfocus = true\n")
        r = self.b("health", "--no-fetch")
        self.assertEqual(r.returncode, 1)
        self.assertIn("brain.toml invalid (1 error(s)) — run brain config --check", r.stdout)
        self.put("brain.toml", "")
        r = self.b("health", "--no-fetch", "--json")
        self.assertEqual((r.returncode, [t["key"] for t in json.loads(r.stdout)["tokens"]]),
                         (0, []), r.stderr)


class StagedFields(StoreCase):
    def test_a_newly_added_unknown_key_is_a_gate_error(self):
        self.stage("projects/u.md", page(extra="mood: fine\n"))
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertIn("unknown key 'mood'", err)
        # declared, it is fine
        self.stage("brain.toml", '[schema]\nextra_fields = ["mood"]\n')
        self.assertEqual(self.staged_check()[0], 0)

    def test_an_unknown_key_already_in_the_store_is_only_a_warning(self):
        self.put("projects/u.md", page(extra="mood: fine\n"))
        self.git("add", "projects/u.md")
        self.git("commit", "-qm", "store: 1 file", "--no-verify")
        self.ok("check")
        self.put("projects/u.md", self.store.joinpath("projects/u.md").read_text(
            encoding="utf-8").replace("# T", "# T\n\nmore"))
        self.git("add", "projects/u.md")
        code, err = self.staged_check()
        self.assertEqual(code, 0, err)
        self.assertIn("warning: projects/u.md: unknown key 'mood'", err)

    def test_a_near_miss_is_an_error_even_when_the_line_is_old(self):
        self.put("projects/u.md", page(extra="quiet-days: 5\n"))
        self.git("add", "projects/u.md")
        self.git("commit", "-qm", "store: 1 file", "--no-verify")
        self.put("projects/u.md", self.store.joinpath("projects/u.md").read_text(
            encoding="utf-8") + "\nmore\n")
        self.git("add", "projects/u.md")
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertEqual(err.count("did you mean 'quiet_days'"), 1)

    def test_an_added_unreadable_line_is_an_error_an_old_one_a_warning(self):
        self.put("projects/u.md", page(extra="stray line\n"))
        self.git("add", "projects/u.md")
        self.git("commit", "-qm", "store: 1 file", "--no-verify")
        text = self.store.joinpath("projects/u.md").read_text(encoding="utf-8")
        self.stage("projects/u.md", text.replace("owner: me\n", "owner: me\nanother stray\n"))
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertIn("another stray", err)
        self.assertIn("warning: projects/u.md:", err)          # the old one is a warning

    def test_shape_fields_are_gate_errors(self):
        self.stage("projects/w1.md", page(extra='with:\n  - "[[pat-doe]]"\n'))
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertIn("'with' is allowed only on series pages", err)

    def test_a_series_without_with_fails_the_gate(self):
        self.stage("resources/n-0000a1.md", page(kind="resource", tags=["series"]))
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertEqual(err.count("series without 'with'"), 1)

    def test_a_staged_parent_cycle_fails_the_gate(self):
        self.stage("areas/c1.md", page(kind="area", extra='parent: "[[c2]]"\n'))
        self.stage("areas/c2.md", page(kind="area", extra='parent: "[[c1]]"\n'))
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertEqual(err.count("parent cycle"), 1)

    def test_with_naming_a_page_that_is_not_staged_fails_the_gate(self):
        self.put("resources/pat-doe.md", page(kind="resource", tags=["person"]))     # untracked
        self.stage("resources/n-0000a1.md", page(kind="resource", tags=["series"],
                                                 extra='with:\n  - "[[pat-doe]]"\n'))
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertIn("broken link [[pat-doe]]", err)

    def test_a_series_and_its_person_commit_one_after_the_other(self):
        """N2 (v20): a series and the person it names are never in one commit."""
        self.put("resources/pat-doe.md", page(kind="resource", tags=["person"]))
        self.put("resources/n-0000a1.md", page(kind="resource", tags=["series"],
                                               extra='with:\n  - "[[pat-doe]]"\ncadence: 1w\n'))
        head = self.git("rev-parse", "HEAD").stdout.strip()
        self.ok("commit", "resources/pat-doe.md")
        self.ok("commit", "resources/n-0000a1.md")
        commits = [self.git("show", "--name-only", "--format=%s", rev).stdout.split()
                   for rev in ("HEAD~1", "HEAD")]
        self.assertEqual(self.git("rev-parse", "HEAD~2").stdout.strip(), head)
        self.assertEqual(commits, [
            ["resources:", "1", "file", "resources/pat-doe.md"],
            ["resources:", "1", "file", "mocs/meetings.md", "resources/n-0000a1.md"]])
        for rel in ("resources/pat-doe.md", "resources/n-0000a1.md"):
            self.assertEqual(self.git("show", "--textconv", f"HEAD:{rel}").stdout,
                             (self.store / rel).read_text(encoding="utf-8"))
        self.assertEqual(self.git("status", "--porcelain").stdout, "")


class StagedPersonal(StoreCase):
    def test_a_staged_frontmatter_block_fails_the_gate(self):
        self.stage("PERSONAL.md", "---\ntitle: x\n---\nbody\n")
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertIn("PERSONAL.md: has YAML frontmatter", err)

    def test_its_links_are_checked_against_the_staged_tree(self):
        self.put("areas/example-area.md", page(kind="area"))                 # not staged
        self.stage("PERSONAL.md", "Read [[example-area]].\n")
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertIn("PERSONAL.md: broken link [[example-area]]", err)
        self.git("add", "areas/example-area.md")
        self.assertEqual(self.staged_check()[0], 0)

    def test_a_staged_deletion_is_a_warning(self):
        self.git("rm", "-q", "PERSONAL.md")
        code, err = self.staged_check()
        self.assertEqual(code, 0)
        self.assertIn("warning: PERSONAL.md: missing", err)

    def test_the_working_file_is_not_what_the_gate_reads(self):
        self.put("PERSONAL.md", "---\ntitle: x\n---\n")                      # unstaged
        self.assertEqual(self.staged_check()[0], 0)
        self.assertEqual(self.b("check").returncode, 1)


class SyncScaffolds(StoreCase):
    @budget(4.5, "three real syncs and two commits through the gate and both hooks, each "
                 "commit over git-crypt (about 1 s a commit)")
    def test_sync_recreates_missing_scaffold_files_and_never_overwrites(self):
        (self.store / "PERSONAL.md").unlink()
        self.ok("sync")
        self.assertTrue((self.store / "PERSONAL.md").is_file())
        self.assertEqual(self.git("status", "--porcelain").stdout.strip(), "")
        self.put("PERSONAL.md", "hi\n")
        self.ok("commit", "PERSONAL.md")
        self.ok("sync")
        self.assertEqual((self.store / "PERSONAL.md").read_text(encoding="utf-8"), "hi\n")
        self.put("brain.toml", "[quiet]\nordinary = 10\n")
        self.ok("commit", "brain.toml")
        self.ok("sync")
        self.assertEqual((self.store / "brain.toml").read_text(encoding="utf-8"),
                         "[quiet]\nordinary = 10\n")

    def test_sync_adds_both_to_a_store_that_lacks_them(self):
        self.git("rm", "-q", "brain.toml", "PERSONAL.md")
        self.git("commit", "-qm", "store: 2 files")
        self.assertEqual(self.git("ls-files", "brain.toml", "PERSONAL.md").stdout, "")
        self.ok("sync")
        self.assertEqual(self.git("ls-files", "brain.toml", "PERSONAL.md").stdout.split(),
                         ["PERSONAL.md", "brain.toml"])
        self.assertEqual(self.git("status", "--porcelain").stdout.strip(), "")
        self.assertEqual(self.b("check").returncode, 0)

    def test_sync_still_refuses_other_dirty_files(self):
        self.put("PERSONAL.md", "mine, uncommitted\n")
        r = self.b("sync")
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted changes", r.stderr)
        self.assertEqual((self.store / "PERSONAL.md").read_text(encoding="utf-8"),
                         "mine, uncommitted\n")

    def assert_sync_refuses_deleted(self, rel):
        head = self.git("rev-parse", "HEAD").stdout.strip()
        blob = self.git("show", "--textconv", f"HEAD:{rel}").stdout
        (self.store / rel).unlink()
        r = self.b("sync")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("uncommitted changes", r.stderr)
        self.assertIn(f" D {rel}", r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), head)   # nothing committed
        self.assertEqual(self.git("show", "--textconv", f"HEAD:{rel}").stdout, blob)
        self.assertFalse((self.store / rel).exists())                         # no stub written

    def test_a_deleted_log_is_not_replaced_by_the_stub(self):
        for i in range(3):
            self.ok("log", f"entry {i}")
        self.ok("commit", "log.md")
        self.assert_sync_refuses_deleted("log.md")

    def test_other_deleted_scaffold_files_are_refused_too(self):
        self.assert_sync_refuses_deleted("index.md")

    def test_a_deleted_customised_personal_md_is_not_replaced_by_the_stub(self):
        self.put("PERSONAL.md", "hi\n")
        self.ok("commit", "PERSONAL.md")
        self.assert_sync_refuses_deleted("PERSONAL.md")

    def test_a_deleted_customised_brain_toml_is_not_replaced_by_the_stub(self):
        self.put("brain.toml", "[quiet]\nordinary = 10\n")
        self.ok("commit", "brain.toml")
        self.assert_sync_refuses_deleted("brain.toml")

    def test_a_staged_deletion_of_the_stub_is_put_back(self):
        self.git("rm", "-q", "PERSONAL.md")
        self.ok("sync")
        self.assertTrue((self.store / "PERSONAL.md").is_file())
        self.assertEqual(self.git("status", "--porcelain").stdout.strip(), "")

    def test_the_templates_are_what_sync_would_create(self):
        tpl = load_brain().template_dir()
        self.assertEqual((self.store / "brain.toml").read_bytes(), (tpl / "brain.toml").read_bytes())
        self.assertEqual((self.store / "PERSONAL.md").read_bytes(),
                         (tpl / "PERSONAL.md").read_bytes())


if __name__ == "__main__":
    unittest.main()
