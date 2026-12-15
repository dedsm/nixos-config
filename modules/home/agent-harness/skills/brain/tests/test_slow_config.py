"""Slow tier: the config layer and the field checks as the gate sees them, against
real git history (staged blobs against working files, staged deletions, sync)."""

from __future__ import annotations

import json
import pathlib
import unittest

from fixture import SandboxCase, budget, git_dates, quiet, require_tools, tclock

DAY = "2026-12-09"
WITH_PAT = 'with:\n  - "[[pat-doe]]"\n'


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

    def head(self):
        return self.git("rev-parse", "HEAD").stdout.strip()


class StagedConfig(StoreCase):
    def test_the_gate_judges_the_staged_blob(self):
        with self.subTest("a valid staged blob passes over a broken working file"):
            self.stage("brain.toml", "[quiet]\nordinary = 10\n")
            self.put("brain.toml", "oops = [\n")
            self.assertEqual(self.staged_check()[0], 0)
            r = self.b("check")                                  # the working file is judged
            self.assertEqual(r.returncode, 1)
            self.assertEqual(quiet(r.stderr).count("brain.toml:1:9: "), 1)
        # An invalid staged blob fails the gate with its key; a fixed working
        # copy does not help. [ui] (v21) is judged there too.
        for text, needle in (("[limits.focus]\nmax = true\n", "limits.focus.max: expected integer"),
                             ('[ui]\nhide = ["inbox"]\n', 'ui.hide: "inbox" is always shown')):
            with self.subTest(text):
                self.stage("brain.toml", text)
                self.put("brain.toml", "")
                code, err = self.staged_check()
                self.assertEqual(code, 1)
                self.assertEqual(err.count(needle), 1, err)
        with self.subTest("a staged deletion means no config, whatever the working file"):
            self.git("rm", "-q", "--cached", "-f", "brain.toml")
            self.put("brain.toml", "oops = [\n")
            self.assertEqual(self.staged_check()[0], 0)
            (self.store / "brain.toml").unlink()                 # as `git rm` leaves it
            self.assertEqual(self.staged_check()[0], 0)

    @budget(3, "a refused and an accepted commit through the gate and both hooks, then a check and a health run")
    def test_the_hook_refuses_an_invalid_config_and_local_toml_never_blocks(self):
        cfg = pathlib.Path(self.sb.env["XDG_CONFIG_HOME"]) / "brain"
        cfg.mkdir(parents=True)
        (cfg / "local.toml").write_text(
            f'[stores."{self.store}".limits.focus]\nmax = 1\n', encoding="utf-8")
        with self.subTest("the hook refuses a commit of an invalid config"):
            self.put("brain.toml", "[quiet]\nfocus = true\n")
            head = self.head()
            r = self.b("commit", "brain.toml")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("quiet.focus: expected integer", r.stderr)
            self.assertEqual(self.head(), head)
        # A valid config commits under the store bucket, with a broken local.toml.
        self.put("brain.toml", "[quiet]\nordinary = 10\n")
        self.ok("commit", "brain.toml")
        self.assertEqual(self.git("log", "-1", "--format=%s").stdout.strip(), "store: 1 file")
        with self.subTest("local.toml's problem is a warning in check and an issue in health"):
            r = self.b("check")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("warning: local.toml: limits.focus.max: not a machine key", r.stderr)
            h = json.loads(self.b("health", "--no-fetch", "--json").stdout)
            self.assertIn("config", [i["key"] for i in h["issues"]])

    def test_the_working_config_in_check_and_health(self):
        with self.subTest("health names an invalid config"):
            self.put("brain.toml", "[quiet]\nfocus = -1\n")
            r = self.b("health", "--no-fetch")
            self.assertEqual(r.returncode, 1)
            self.assertIn("brain.toml invalid (1 error(s)) — run brain config --check", r.stdout)
        with self.subTest("check with explicit paths still judges the config"):
            self.put("projects/p1.md", page())
            r = self.b("check", "projects/p1.md")
            self.assertEqual(r.returncode, 1)
            self.assertIn("quiet.focus: must be between 0 and 365", r.stderr)
            (self.store / "projects/p1.md").unlink()
        with self.subTest("a valid config: no token"):
            self.put("brain.toml", "")
            r = self.b("health", "--no-fetch", "--json")
            self.assertEqual((r.returncode, [t["key"] for t in json.loads(r.stdout)["tokens"]]),
                             (0, []), r.stderr)
        with self.subTest("an untracked brain.toml warns"):
            self.git("rm", "-q", "--cached", "brain.toml")
            self.git("commit", "-qm", "store: 1 file")
            r = self.b("check")
            self.assertEqual(r.returncode, 0)
            self.assertIn("warning: brain.toml: untracked", r.stderr)
        with self.subTest("an ignored brain.toml warns"):
            self.put(".gitignore", self.store.joinpath(".gitignore").read_text(encoding="utf-8")
                     + "\nbrain.toml\n")
            self.assertIn("warning: brain.toml: ignored by .gitignore", self.b("check").stderr)


class StagedFields(StoreCase):
    @budget(3.5, "a commit of three pages, ten more staged, three gate checks and a store check: every field rule against one index")
    def test_added_lines_are_errors_old_ones_warnings(self):
        """The field rules as the gate applies them: an unknown key or an
        unreadable line is an error on an added line and a warning on an old
        one; a near miss, a shape rule, a series without `with`, a parent cycle
        and a link to an unstaged page are errors."""
        for rel, extra in (("projects/u.md", "mood: fine\n"),
                           ("projects/q.md", "quiet-days: 5\n"),
                           ("projects/s.md", "stray line\n")):
            self.put(rel, page(extra=extra))
        self.git("add", "projects")
        self.git("commit", "-qm", "store: 3 files", "--no-verify")
        with self.subTest("check: the near miss is the one error"):
            errors = [ln for ln in quiet(self.b("check").stderr).splitlines()
                      if ln.startswith("error:")]
            self.assertEqual(len(errors), 1, errors)
            self.assertIn("projects/q.md: key 'quiet-days'", errors[0])
        with self.subTest("an unknown key already in the store is only a warning"):
            self.stage("projects/u.md", self.store.joinpath("projects/u.md").read_text(
                encoding="utf-8").replace("# T", "# T\n\nmore"))
            code, err = self.staged_check()
            self.assertEqual(code, 0, err)
            self.assertIn("warning: projects/u.md: unknown key 'mood'", err)
        self.stage("projects/q.md", self.store.joinpath("projects/q.md").read_text(
            encoding="utf-8") + "\nmore\n")
        self.stage("projects/s.md", self.store.joinpath("projects/s.md").read_text(
            encoding="utf-8").replace("owner: me\n", "owner: me\nanother stray\n"))
        self.stage("projects/n.md", page(extra="mood: fine\n"))
        self.stage("projects/w1.md", page(extra=WITH_PAT))
        self.stage("resources/n-0000a1.md", page(kind="resource", tags=["series"]))
        self.stage("areas/c1.md", page(kind="area", extra='parent: "[[c2]]"\n'))
        self.stage("areas/c2.md", page(kind="area", extra='parent: "[[c1]]"\n'))
        self.put("resources/pat-doe.md", page(kind="resource", tags=["person"]))   # untracked
        self.stage("resources/n-0000a2.md", page(kind="resource", tags=["series"], extra=WITH_PAT))
        code, err = self.staged_check()
        self.assertEqual(code, 1, err)
        lines = err.splitlines()
        errors = [ln for ln in lines if not ln.startswith("warning:")]
        warnings = [ln for ln in lines if ln.startswith("warning:")]
        for name, where, needle, count in (
                ("a newly added unknown key is an error", errors,
                 "projects/n.md: unknown key 'mood'", 1),
                ("a near miss is an error even when the line is old", errors,
                 "did you mean 'quiet_days'", 1),
                ("an added unreadable line is an error", errors, "another stray", 1),
                ("an old unreadable line is a warning", warnings, "projects/s.md:", 1),
                ("a shape field is an error", errors, "'with' is allowed only on series pages", 1),
                ("a series without with is an error", errors, "series without 'with'", 1),
                ("a staged parent cycle is an error", errors, "parent cycle", 1),
                ("with naming a page that is not staged is an error", errors,
                 "resources/n-0000a2.md: broken link [[pat-doe]]", 1)):
            with self.subTest(name):
                self.assertEqual(sum(needle in ln for ln in where), count, err)
        with self.subTest("declared in the staged brain.toml, the unknown key is fine"):
            self.stage("brain.toml", '[schema]\nextra_fields = ["mood"]\n')
            code, err = self.staged_check()
            self.assertNotIn("unknown key 'mood'", err)
            self.assertIn("parent cycle", err)


class StagedPersonal(StoreCase):
    def test_the_gate_reads_the_staged_personal_md(self):
        with self.subTest("the working file is not what the gate reads"):
            self.put("PERSONAL.md", "---\ntitle: x\n---\n")                  # unstaged
            self.assertEqual(self.staged_check()[0], 0)
            self.assertEqual(self.b("check").returncode, 1)
        with self.subTest("a staged frontmatter block fails the gate"):
            self.stage("PERSONAL.md", "---\ntitle: x\n---\nbody\n")
            code, err = self.staged_check()
            self.assertEqual(code, 1)
            self.assertIn("PERSONAL.md: has YAML frontmatter", err)
        with self.subTest("its links are checked against the staged tree"):
            self.put("areas/example-area.md", page(kind="area"))             # not staged
            self.stage("PERSONAL.md", "Read [[example-area]].\n")
            code, err = self.staged_check()
            self.assertEqual(code, 1)
            self.assertIn("PERSONAL.md: broken link [[example-area]]", err)
            self.git("add", "areas/example-area.md")
            self.assertEqual(self.staged_check()[0], 0)
        with self.subTest("a staged deletion is a warning"):
            self.git("rm", "-q", "-f", "PERSONAL.md")
            code, err = self.staged_check()
            self.assertEqual(code, 0)
            self.assertIn("warning: PERSONAL.md: missing", err)


class SyncScaffolds(StoreCase):
    def assert_put_back(self, rels):
        tpl = pathlib.Path(self.sb.env["BRAIN_TEMPLATE_DIR"])
        for rel in rels:
            self.assertEqual((self.store / rel).read_bytes(), (tpl / rel).read_bytes(), rel)
        self.assertEqual(self.git("ls-files", *rels).stdout.split(), sorted(rels))
        self.assertEqual(self.git("status", "--porcelain").stdout.strip(), "")

    @budget(5.5, "four syncs (one refused, one committing what it puts back), a git commit and a check: the stub in each deletion state")
    def test_sync_puts_back_a_missing_stub(self):
        with self.subTest("a modified PERSONAL.md is dirt: refused and kept"):
            self.put("PERSONAL.md", "mine, uncommitted\n")
            r = self.b("sync")
            self.assertEqual(r.returncode, 1)
            self.assertIn("uncommitted changes", r.stderr)
            self.assertEqual((self.store / "PERSONAL.md").read_text(encoding="utf-8"),
                             "mine, uncommitted\n")
            self.git("checkout", "--", "PERSONAL.md")
        with self.subTest("a deleted stub"):
            (self.store / "PERSONAL.md").unlink()
            self.ok("sync")
            self.assert_put_back(["PERSONAL.md"])
        with self.subTest("a staged deletion of the stub"):
            self.git("rm", "-q", "PERSONAL.md")
            self.ok("sync")
            self.assert_put_back(["PERSONAL.md"])
        with self.subTest("a store whose history lacks both"):
            self.git("rm", "-q", "brain.toml", "PERSONAL.md")
            self.git("commit", "-qm", "store: 2 files")
            self.assertEqual(self.git("ls-files", "brain.toml", "PERSONAL.md").stdout, "")
            self.ok("sync")
            self.assert_put_back(["PERSONAL.md", "brain.toml"])
            self.assertEqual(self.b("check").returncode, 0)

    @budget(4.5, "a commit of three customised files, a sync over them, and a refused sync")
    def test_sync_never_overwrites_nor_replaces_a_customised_file(self):
        mine = {"PERSONAL.md": "hi\n", "brain.toml": "[quiet]\nordinary = 10\n"}
        for rel, text in mine.items():
            self.put(rel, text)
        for i in range(3):
            self.ok("log", f"entry {i}")
        self.ok("commit", "PERSONAL.md", "brain.toml", "log.md")
        self.ok("sync")
        for rel, text in mine.items():
            self.assertEqual((self.store / rel).read_text(encoding="utf-8"), text,
                             f"sync overwrote {rel}")
        # Deleted, a customised file (or a log, or the index) is uncommitted
        # work: sync refuses, commits nothing and writes no stub.
        rels = ["PERSONAL.md", "brain.toml", "index.md", "log.md"]
        head = self.head()
        blobs = {rel: self.git("show", "--textconv", f"HEAD:{rel}").stdout for rel in rels}
        for rel in rels:
            (self.store / rel).unlink()
        r = self.b("sync")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("uncommitted changes", r.stderr)
        self.assertEqual(self.head(), head)
        for rel in rels:
            with self.subTest(rel):
                self.assertIn(f" D {rel}", r.stderr)
                self.assertEqual(self.git("show", "--textconv", f"HEAD:{rel}").stdout, blobs[rel])
                self.assertFalse((self.store / rel).exists(), "a stub was written")


if __name__ == "__main__":
    unittest.main()
