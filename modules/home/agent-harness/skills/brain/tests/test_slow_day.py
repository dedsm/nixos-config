"""Slow tier: `day` and `health` against a real git store and the real dstask: the
last-fetch time, `day` never fetching, parity with `health --no-fetch`, a dstask
context ignored by `show-open --`, the gate's horizon and milestone rules on the
staged tree, and the golden documents (the contract consumers such as the Claude
Code pane are built against). Regenerate the golden files after a deliberate
change with BRAIN_UPDATE_GOLDEN=1."""

from __future__ import annotations

import json
import shutil
import unittest

import fake_dstask
from fixture import T0, SandboxCase, assert_golden, budget, require_tools, tclock
from workload import DAY, fm, task

OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n[due]\nlead_days = 3\n' \
       '[limits.active]\nmax = 1\n[verify]\ngrace_days = 90\n'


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

    def fetches(self, since=0):
        lines = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        return lines, [ln for ln in lines[since:] if " fetch" in f" {ln}"]

    @budget(3, "a fetching `brain health`, then four `brain day` runs and `brain health "
               "--no-fetch`, git through a logging wrapper, over decrypting reads")
    def test_day_never_fetches_and_reports_the_last_fetch(self):
        with self.subTest("before any fetch: the remote is stale, and day does not fetch"):
            doc = json.loads(self.ok("day", "--json").stdout)
            lines, fetched = self.fetches()
            self.assertTrue(lines, "git was not reached through BRAIN_GIT")
            self.assertEqual(fetched, [])
            remote = doc["sources"]["remote"]
            self.assertEqual((remote["state"], remote["fetched_at"]), ("stale", None))
            self.assertEqual(doc["sources"]["git"]["state"], "ok")
        with self.subTest("health fetches; a clean store is silent and exits 0"):
            r = self.b("health", "--json")
            self.assertEqual((r.returncode, json.loads(r.stdout)["tokens"]), (0, []), r.stderr)
            self.assertTrue(self.fetches()[1])
        with self.subTest("then day reports the fetch, without fetching"):
            n = len(self.fetches()[0])
            doc = json.loads(self.ok("day", "--json").stdout)
            remote = doc["sources"]["remote"]
            self.assertEqual((remote["state"], remote["behind"], remote["ahead"]), ("ok", 0, 0))
            self.assertRegex(remote["fetched_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
            self.assertRegex(self.ok("day").stdout.splitlines()[0], r"fetched \d\d:\d\d")
            self.assertEqual(self.fetches(n)[1], [])
        with self.subTest("health without fetching matches day"):
            self.rich()
            day = json.loads(self.ok("day", "--json").stdout)
            r = self.b("health", "--no-fetch", "--json")
            self.assertEqual(r.returncode, 1, r.stderr)
            health = json.loads(r.stdout)
            self.assertTrue(day["tokens"])
            self.assertEqual(day["tokens"], health["tokens"])
            self.assertEqual(day["sources"], health["sources"])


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


class StagedGate(WorkloadStore):
    def staged_check(self, *paths):
        if paths:
            self.sb.git(self.store, "add", *paths)
        r = self.b("check", "--staged")
        return r.returncode, r.stderr

    def parent(self, child, parent):
        p = self.store / "goals" / f"{child}.md"
        p.write_text(p.read_text(encoding="utf-8").replace(
            "owner: me", f'owner: me\nparent: "[[{parent}]]"'), encoding="utf-8")

    @budget(6, "two hookless commits, four goals made with the CLI and their repairs, then "
               "seven runs of the staged gate (`brain check --staged`), over real git")
    def test_the_horizon_and_milestone_rules_on_the_staged_tree(self):
        """One store through every staged-gate case of the horizon and milestone
        rules; each step's message names it, and each starts from the store the
        step before left (the commits are hookless: the gate under test is the
        `check --staged` run here)."""
        commit = ("commit", "-qn", "-m")
        # a v19 pair: two goals of the default horizon, one under the other, committed
        self.ok("new", "goal", "g1", "--status", "active")
        self.ok("new", "goal", "g2", "--status", "active")
        self.parent("g2", "g1")
        self.sb.git(self.store, "add", "goals")
        self.sb.git(self.store, *commit, "goals: 2 files", extra=tclock(T0))
        r = self.b("check")
        self.assertEqual(r.returncode, 1, "a committed v19 pair: an error in check")
        self.assertIn("brain set g1 horizon half", r.stderr)
        self.assertIn("re-parent the child", r.stderr)
        self.put("projects/p1.md", fm("P1"))
        code, err = self.staged_check("projects/p1.md")
        self.assertEqual((code, "horizon nesting" in err), (1, True),
                         "a committed v19 pair: an error in the gate too, whatever is staged")
        self.ok("set", "g1", "horizon", "half")
        self.assertEqual(self.staged_check("goals")[0], 0, "the remedy repairs the v19 pair")
        # an added pair is refused, and the remedy fixes it
        self.ok("new", "goal", "g3", "--status", "active", "--horizon", "quarter")
        self.ok("new", "goal", "g4", "--status", "active")
        self.parent("g4", "g3")
        code, err = self.staged_check("goals")
        self.assertEqual(code, 1, "an added nesting pair is refused")
        self.assertIn("horizon nesting", err)
        self.ok("set", "g3", "horizon", "year")
        # with a well-formed dated milestone staged beside it
        self.put("projects/p2.md", fm("P2") + "\n## Milestones\n\n- [ ] 2026-12-30 — fine\n")
        code, err = self.staged_check("goals", "projects/p2.md")
        self.assertEqual(code, 0, f"the repaired pair and a dated milestone pass: {err}")
        # a near-miss milestone: an error when added, a warning when not
        self.put("projects/p3.md", fm("P3") + "\n## Milestones\n\n- [ ] 2026-12-3 — early\n")
        code, err = self.staged_check("projects/p3.md")
        self.assertEqual(code, 1, "an added near-miss milestone is an error")
        self.assertIn("error: projects/p3.md:", err)
        self.assertIn("- [ ] YYYY-MM-DD — <text>", err)
        self.sb.git(self.store, *commit, "projects: 3 files", extra=tclock(T0))
        p = self.store / "projects" / "p3.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nA line about it.\n", encoding="utf-8")
        code, err = self.staged_check("projects/p3.md")
        self.assertEqual(code, 0, f"a near-miss already committed is no error: {err}")
        self.assertIn("warning: projects/p3.md:", err)


class Golden(WorkloadStore):
    """The two documents consumers are built against, from one fixed store."""

    def golden(self, name, doc, store):
        # A remedy may name a manual file by its path on this machine.
        assert_golden(self, name, doc, stores=(store,), templates=True)

    @budget(2, "`brain day --json` and `brain health --json` over decrypting reads")
    def test_day_and_health(self):
        self.rich()
        self.golden("day.json", json.loads(self.ok("day", "--json").stdout), self.store)
        r = self.b("health", "--no-fetch", "--json")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.golden("health.json", json.loads(r.stdout), self.store)

    def test_day_of_a_plain_store(self):
        """A never-encrypted store's document, with its `encryption` token."""
        store = self.sb.mkstore("pl", plain=True)
        doc = json.loads(self.ok("day", "--json", extra={"BRAIN_DIR": str(store)}).stdout)
        self.assertEqual(doc["sources"]["encryption"]["state"], "plain")
        self.golden("day-plain.json", doc, store)


if __name__ == "__main__":
    unittest.main()
