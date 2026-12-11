"""Slow tier: `day` and `health` against a real git store and the real dstask: the
last-fetch time, `day` never fetching, parity with `health --no-fetch`, a dstask
context ignored by `show-open --`, the gate's horizon and milestone rules on the
staged tree, and the golden documents (the contract consumers such as the Claude
Code pane are built against). Regenerate the golden files after a deliberate
change with BRAIN_UPDATE_GOLDEN=1."""

from __future__ import annotations

import json
import os
import shutil
import unittest

import fake_dstask
import schemacheck
from fixture import HERE, SKILL, T0, TEMPLATES, SandboxCase, budget, require_tools, tclock
from workload import DAY, fm, task

GOLDEN = HERE / "golden"
OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n[due]\nlead_days = 3\n' \
       '[limits.active]\nmax = 1\n[verify]\ngrace_days = 90\n'


def schema(name):
    return json.loads((SKILL / "schemas" / name).read_text(encoding="utf-8"))


class WorkloadStore(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp4")
        self.tasks_file = self.sb.root / "tasks.json"
        self.tasks_file.write_text("[]", encoding="utf-8")
        self.shim = fake_dstask.install(self.sb.root / "bin", "json", tasks=self.tasks_file)
        self.env = {"BRAIN_DIR": str(self.store), "BRAIN_DSTASK": str(self.shim),
                    **tclock(DAY)}

    def put(self, rel, text):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def b(self, *args, extra=None):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})})

    def ok(self, *args, extra=None):
        r = self.b(*args, extra=extra)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def rich(self):
        self.put("brain.toml", OWED)
        self.put("resources/pat-doe.md", fm("Pat Doe", "resource", tags=["person"]))
        self.put("projects/o1.md", fm("Example overdue", due="2026-12-05", attention="focus",
                                       next="agree scope", summary="an overdue project"))
        self.put("projects/s1.md", fm("Example due soon", due="2026-12-11",
                                       summary="due inside the lead"))
        self.put("projects/q1.md", fm("Example quiet", created="2026-10-01"))
        self.put("projects/w1.md", fm("Example waiting-on-nothing", status="blocked"))
        self.put("projects/u1.md", fm("Example unscheduled", status="planned"))
        self.put("goals/y1.md", fm("Example year goal", "goal", horizon="year", due="2027-06-30")
                 + "\n## Milestones\n\n- [ ] 2027-01-15 — first cut\n")
        self.put("goals/q1.md", fm("Example quarter goal", "goal", due="2026-12-31"))
        self.tasks_file.write_text(json.dumps([
            task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00", n=1,
                 summary="port guarantees", priority="P1"),
            task("u2", ["waiting", "pat-doe"], created="2026-12-03T10:00:00+01:00", n=2,
                 summary="estimate"),
            task("u3", ["owed"], created="2026-12-08T10:00:00+01:00", n=3, summary="follow up"),
        ]), encoding="utf-8")


class Remote(WorkloadStore):
    def setUp(self):
        super().setUp()
        bare = self.sb.root / "origin.git"
        self.sb.empty_repo(bare, bare=True)
        self.sb.git(self.store, "remote", "add", "origin", str(bare))
        # the remote's starting point: no P1 run (it has its own tests)
        self.sb.git(self.store, "push", "-q", "--no-verify", "-u", "origin", "main")
        self.log = self.sb.root / "git.log"
        wrapper = self.sb.root / "gitlog"
        wrapper.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_GIT_LOG"\n'
                           f'exec "{shutil.which("git")}" "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
        self.env.update({"BRAIN_GIT": str(wrapper), "FAKE_GIT_LOG": str(self.log)})

    def fetching_health(self):
        """`health` without --no-fetch: never exit 2, and the exit code agrees with
        the tokens (1 with any, 0 with none). Returns the token keys."""
        r = self.b("health", "--json")
        self.assertIn(r.returncode, (0, 1), r.stderr)
        keys = [t["key"] for t in json.loads(r.stdout)["tokens"]]
        self.assertEqual(r.returncode, 1 if keys else 0, keys)
        return keys

    def logged(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    @budget(1.5, "four `brain day` runs and a fetching `brain health`, git through a logging wrapper")
    def test_day_never_fetches_and_reports_the_last_fetch(self):
        doc = json.loads(self.ok("day", "--json").stdout)
        self.assertTrue(self.logged(), "git was not reached through BRAIN_GIT")
        self.assertFalse([ln for ln in self.logged() if " fetch" in f" {ln}"])
        remote = doc["sources"]["remote"]
        self.assertEqual((remote["state"], remote["fetched_at"]), ("stale", None))
        self.assertEqual(doc["sources"]["git"]["state"], "ok")
        self.assertEqual(self.fetching_health(), [])            # health fetches; a clean store is silent
        self.assertTrue([ln for ln in self.logged() if " fetch" in f" {ln}"])
        doc = json.loads(self.ok("day", "--json").stdout)
        remote = doc["sources"]["remote"]
        self.assertEqual((remote["state"], remote["behind"], remote["ahead"]), ("ok", 0, 0))
        self.assertRegex(remote["fetched_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        n = len(self.logged())
        self.ok("day")
        self.assertFalse([ln for ln in self.logged()[n:] if " fetch" in f" {ln}"])

    @budget(1.5, "a fetching `brain health`, then `brain day` and `brain health` over decrypting reads")
    def test_health_without_fetching_matches_day(self):
        self.rich()
        self.fetching_health()                                   # one fetch, so FETCH_HEAD exists
        day = json.loads(self.ok("day", "--json").stdout)
        r = self.b("health", "--no-fetch", "--json")
        health = json.loads(r.stdout)
        self.assertEqual(day["tokens"], health["tokens"])
        self.assertEqual(day["sources"], health["sources"])
        self.assertTrue(day["tokens"])

    @budget(1.5, "a fetching `brain health`, then `brain day` over decrypting reads")
    def test_the_text_header_names_the_last_fetch(self):
        self.fetching_health()
        self.assertRegex(self.ok("day").stdout.splitlines()[0], r"fetched \d\d:\d\d")


class RealDstask(SandboxCase):
    def test_a_dstask_context_does_not_hide_tasks_from_show_open_dashdash(self):
        require_tools("dstask", "git")
        store = self.sb.mkstore("wp4ctx")
        repo = self.sb.root / "dstask"
        env = {"DSTASK_GIT_REPO": str(repo)}
        for k, v in (("user.name", "t"), ("user.email", "t@example.invalid")):
            self.sb.run(["git", "config", "--global", k, v], check=True)

        def dstask(*args, input_text=None):
            r = self.sb.run(["dstask", *args], input_text=input_text, extra=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return r.stdout
        dstask("add", "first", "+owed", "+pat-doe", input_text="y\n")
        dstask("add", "second", "+owed", "+sam-roe")
        dstask("context", "+pat-doe")
        shown = json.loads(dstask("show-open"))
        self.assertEqual(len(shown), 1, "the context should hide a task from a bare show-open")
        (store / "brain.toml").write_text(OWED, encoding="utf-8")
        r = self.sb.brain("day", "--json", extra={"BRAIN_DIR": str(store), **tclock(T0),
                                                  "DSTASK_GIT_REPO": str(repo)})
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["sources"]["dstask"]["state"], "ok", doc["sources"]["dstask"])
        self.assertEqual(sorted(i["title"] for i in doc["sections"]["owed"]),
                         ["first", "second"])


@budget(1.5, "goals made with the CLI, then the staged gate (`brain check --staged`) run two or three times over real git")
class StagedGate(WorkloadStore):
    def staged_check(self):
        r = self.b("check", "--staged")
        return r.returncode, r.stderr

    def test_an_added_nesting_pair_is_refused_and_the_remedy_fixes_it(self):
        self.ok("new", "goal", "g1", "--status", "active", "--horizon", "quarter")
        self.ok("new", "goal", "g2", "--status", "active")
        text = (self.store / "goals" / "g2.md").read_text(encoding="utf-8")
        (self.store / "goals" / "g2.md").write_text(
            text.replace("owner: me", 'owner: me\nparent: "[[g1]]"'), encoding="utf-8")
        self.sb.git(self.store, "add", "goals")
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertIn("horizon nesting", err)
        self.ok("set", "g1", "horizon", "year")
        self.sb.git(self.store, "add", "goals")
        self.assertEqual(self.staged_check()[0], 0)

    def test_a_committed_v19_pair_stays_an_error_in_check_and_in_the_gate(self):
        self.ok("new", "goal", "g1", "--status", "active")
        self.ok("new", "goal", "g2", "--status", "active")
        p = self.store / "goals" / "g2.md"
        p.write_text(p.read_text(encoding="utf-8").replace("owner: me", 'owner: me\nparent: "[[g1]]"'),
                     encoding="utf-8")
        self.sb.git(self.store, "add", "goals")
        self.sb.git(self.store, "commit", "-qn", "-m", "goals: 2 files", extra=tclock(T0))
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("brain set g1 horizon half", r.stderr)
        self.assertIn("re-parent the child", r.stderr)
        self.put("projects/p1.md", fm("P1"))
        self.sb.git(self.store, "add", "projects/p1.md")
        code, err = self.staged_check()
        self.assertEqual((code, "horizon nesting" in err), (1, True))
        self.ok("set", "g1", "horizon", "half")
        self.sb.git(self.store, "add", "goals")
        self.assertEqual(self.staged_check()[0], 0)

    def test_a_near_miss_milestone_is_an_error_when_added_and_a_warning_when_not(self):
        self.put("projects/p1.md", fm("P1") + "\n## Milestones\n\n- [ ] 2026-12-3 — early\n")
        self.sb.git(self.store, "add", "projects/p1.md")
        code, err = self.staged_check()
        self.assertEqual(code, 1)
        self.assertIn("error: projects/p1.md:", err)
        self.assertIn("- [ ] YYYY-MM-DD — <text>", err)
        self.sb.git(self.store, "commit", "-qn", "-m", "projects: 1 file", extra=tclock(T0))
        p = self.store / "projects" / "p1.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nA line about it.\n", encoding="utf-8")
        self.sb.git(self.store, "add", "projects/p1.md")
        code, err = self.staged_check()
        self.assertEqual(code, 0, err)
        self.assertIn("warning: projects/p1.md:", err)

    def test_a_well_formed_dated_milestone_passes_the_gate(self):
        self.put("projects/p1.md", fm("P1") + "\n## Milestones\n\n- [ ] 2026-12-30 — fine\n")
        self.sb.git(self.store, "add", "projects/p1.md")
        self.assertEqual(self.staged_check()[0], 0)


class Golden(WorkloadStore):
    """The two documents consumers are built against, from one fixed store."""

    @staticmethod
    def normalise(doc):
        if "generated_at" in doc:                     # brain.day/1 has it; brain.health/1 does not
            doc["generated_at"] = "<generated_at>"
        if doc.get("store"):
            doc["store"]["path"] = "<store>"
        return doc

    def compare(self, name, doc):
        path = GOLDEN / name
        text = json.dumps(self.normalise(doc), indent=2, ensure_ascii=False) + "\n"
        # A remedy may name a manual file by its path on this machine.
        for tdir in sorted({str(TEMPLATES.resolve()), str(TEMPLATES)}, key=len, reverse=True):
            text = text.replace(tdir, "<templates>")
        if os.environ.get("BRAIN_UPDATE_GOLDEN") == "1":
            GOLDEN.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.assertTrue(path.exists(), f"{path}: missing (BRAIN_UPDATE_GOLDEN=1 writes it)")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), json.loads(text), name)

    def test_day(self):
        self.rich()
        doc = json.loads(self.ok("day", "--json").stdout)
        self.assertEqual(schemacheck.check(doc, schema("brain.day.v1.json")), [])
        self.compare("day.json", doc)

    def test_day_of_a_plain_store(self):
        """A never-encrypted store's document, with its `encryption` token."""
        store = self.sb.mkstore("pl", plain=True)
        doc = json.loads(self.ok("day", "--json", extra={"BRAIN_DIR": str(store)}).stdout)
        self.assertEqual(schemacheck.check(doc, schema("brain.day.v1.json")), [])
        self.assertEqual(doc["sources"]["encryption"]["state"], "plain")
        self.compare("day-plain.json", doc)

    def test_health(self):
        self.rich()
        r = self.b("health", "--no-fetch", "--json")
        self.assertEqual(r.returncode, 1, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(schemacheck.check(doc, schema("brain.health.v1.json")), [])
        self.compare("health.json", doc)


if __name__ == "__main__":
    unittest.main()
