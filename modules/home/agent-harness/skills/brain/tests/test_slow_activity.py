"""Slow tier: the activity clock (design M6) on real git histories with fixed
author dates. What dates a page (a body or status change, a log line naming it,
an uncommitted change, `created`) and what does not (other frontmatter, a link
rewrite, a mechanical commit, a merge commit, the committer date, a rotation's
moved lines), the clock's own rename pairing, an area dated by its descendants,
the degraded cases (a shallow clone, a git that fails or overruns the budget),
the cache (`.git/brain/activity-v<ALGO>.json`: reused, extended, recomputed after
a reset, an ALGO bump or a change of the paths read, never holding page text),
and who warms it (`brain sync`, the post-commit hook's detached start). Commits
here skip the hooks (core.hooksPath=/dev/null) unless a test is about a hook, so
no background warm races a test's own cache checks."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

from fixture import SandboxCase, budget, git_dates, load_brain, require_tools, tclock
from workload import fm

TODAY = "2026-12-09"

# Run by the detached start in place of the warm itself: it records how it was
# started, runs the real warm command (its argv after the FIFO) and writes the
# report to the FIFO once the warm has exited. Without the test's environment
# (no mark, no BRAIN_DIR) it does not run the warm at all: a CLI started
# without BRAIN_DIR would warm the real ~/brain.
WARM_REPORTER = """\
import json, os, subprocess, sys
fifo, cmd = sys.argv[1], sys.argv[2:]
null = os.stat(os.devnull)
report = {"own_session": os.getsid(0) == os.getpid(),
          "stdin_null": os.path.samestat(os.fstat(0), null),
          "stdout_null": os.path.samestat(os.fstat(1), null),
          "mark": os.environ.get("BRAIN_T_MARK"), "argv_tail": cmd[-2:]}
report["code"] = None
if report["mark"] and os.environ.get("BRAIN_DIR"):
    report["code"] = subprocess.run(cmd).returncode
with open(fifo, "w", encoding="utf-8") as f:
    f.write(json.dumps(report))
"""


class History(SandboxCase):
    def setUp(self):
        super().setUp()
        self.git_bin = require_tools("git")["git"]
        self.store = self.sb.mkstore("act")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(TODAY)}
        # mkstore's commit skips the post-commit hook, so no background warm
        # is running: every test starts without a cache, deterministically.
        self.assertEqual(self.cache_files(), [])

    # -- building a history -------------------------------------------------

    def put(self, rel, text):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def read(self, rel):
        return (self.store / rel).read_text(encoding="utf-8")

    def append(self, rel, text):
        self.put(rel, self.read(rel) + text)

    def replace(self, rel, old, new):
        t = self.read(rel)
        self.assertIn(old, t)
        self.put(rel, t.replace(old, new, 1))

    def commit(self, date, *paths, msg="store: 1 file", extra=None):
        """Stage `paths` (everything when none) and commit at `date` (author and
        committer), running no hook (no gate, no background warm)."""
        self.sb.git(self.store, "add", "-A", "--", *(paths or ["."]))
        self.sb.git(self.store, "-c", "core.hooksPath=/dev/null", "commit", "-q",
                    "--allow-empty", "-m", msg,
                    extra={**tclock(date), **git_dates(date), **(extra or {})})
        return self.sb.git(self.store, "rev-parse", "HEAD").stdout.strip()

    def log_line(self, date, text, rel="log.md"):
        """A log entry placed newest-first, as `brain log` places it."""
        p = self.store / rel
        old = p.read_text(encoding="utf-8") if p.exists() else None
        self.put(rel, load_brain()._log_insert(old, f"- {date} — {text}"))

    def page(self, rel="projects/px.md", created="2026-11-01", **kw):
        """A page whose title and body are its stem's own, so no two pages of
        a history look alike to the clock's rename pairing."""
        stem = rel.rsplit("/", 1)[-1][:-3]
        self.put(rel, fm(stem.upper(), created=created, **kw)
                 + f"\nwork notes on {stem}, kept apart from the others\n")

    # -- reading it -----------------------------------------------------------

    def b(self, *args, extra=None, **kw):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})}, **kw)

    def ok(self, *args, extra=None):
        r = self.b(*args, extra=extra)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def activity(self, ref="px"):
        """A page's effective activity (an area's from its descendants)."""
        return json.loads(self.ok("config", "--page", ref, "--json").stdout)["activity"]

    def date(self, ref="px"):
        return self.activity(ref)["date"]

    def cache_files(self):
        d = self.store / ".git" / "brain"
        return sorted(d.glob("activity-v*.json")) if d.is_dir() else []


class WhatCounts(History):
    @budget(10, "one history of about thirty commits over git-crypt (`brain set`, `brain mv`, two "
                "`brain rotate-log` runs and a `brain commit` through the gate among them), "
                "then three reads")
    def test_what_dates_a_page(self):
        """One history in which each page meets one rule; the dates are read
        once at the end, so a rule that leaks into another page's date fails
        that page's subtest. Commit dates rise with the history except where a
        rule needs otherwise (a log heading, a rebase)."""
        P = "projects/"
        # an area, its goal and the goal's child; the child is worked on later
        self.put("areas/a1.md", fm("A1", "area", created="2026-09-01"))
        self.put("goals/g1.md", fm("G1", "goal", created="2026-09-01", attention="focus",
                                   parent='"[[a1]]"'))
        self.page(P + "c1.md", created="2026-09-01", parent='"[[g1]]"')
        self.page(P + "b1.md", created="2026-09-01", status="blocked")
        self.commit("2026-09-01")
        names = ("body", "stamps", "status", "linker", "other", "mech", "fmonly", "draft",
                 "rebased", "merged", "filler", "ren-exact", "ren-ws", "ren-edit", "lgonly",
                 "lgfm", "lgbody", "lgreflow", "lgarch", "lglabel", "lgheading", "lgpath",
                 "lgmech", "lglink", "beside")
        for n in names:
            self.page(f"{P}{n}.md")
        self.append(P + "linker.md", "See [[other]].\n")
        self.append(P + "lglink.md", "see [[other]] for the contract\n")
        self.log_line("2026-11-01", "made [[other]]")
        self.commit("2026-11-01")
        # frontmatter stamps (a `brain set` among them) are no activity
        self.ok("set", "stamps", "verified", "2026-11-10", extra=tclock("2026-11-10"))
        self.replace(P + "stamps.md", "owner: me", "owner: me\nnext: call them\ndue: 2027-01-01")
        for n in ("ren-exact", "ren-ws", "ren-edit"):
            self.append(f"{P}{n}.md", f"progress on {n}\n")
        self.commit("2026-11-10")
        # mechanical commits, by subject and by trailer, are no activity
        self.append(P + "mech.md", "synced line\n")
        self.commit("2026-11-10", msg="brain sync: mechanical refresh (v19 → v20)")
        self.append(P + "mech.md", "trailer line\n")
        self.commit("2026-11-11", msg="store: 1 file\n\nBrain-Mechanical: true")
        # the status line counts (`brain done`, named by its path without `.md`)
        self.ok("done", "projects/status", extra=tclock("2026-11-15"))
        self.assertIn("status: done", self.read(P + "status.md"))
        self.commit("2026-11-15")
        self.append(P + "body.md", "more notes\n")
        body_sha = self.commit("2026-11-20")
        # a log-only commit counts on its author date, not the entry's own
        self.log_line("2026-01-01", "called the vendor about [[lgonly]]")
        lgonly_sha = self.commit("2026-11-20", "log.md", msg="log")
        # a log entry beside a frontmatter-only change is dropped; beside any
        # body change, a reflow included, it counts
        self.replace(P + "lgfm.md", "verified: 2026-11-01", "verified: 2026-11-20")
        self.log_line("2026-11-20", "weekly review: [[lgfm]]")
        self.append(P + "lgbody.md", "decided\n")
        self.log_line("2026-11-20", "decided [[lgbody]]")
        self.replace(P + "lgreflow.md", "kept apart from", "kept   apart from")
        self.append(P + "lgreflow.md", "\n")
        self.log_line("2026-11-20", "tidied [[lgreflow]] after the call")
        self.commit("2026-11-20")
        # a line in the log archive counts; labelled, heading and path links resolve
        self.log_line("2026-11-21", "archived mention of [[lgarch]]", rel="log-archive/2026.md")
        self.commit("2026-11-21")
        for link in ("[[lglabel|the project]]", "[[lgheading#Notes]]", "[[projects/lgpath]]"):
            self.log_line("2026-11-22", f"about {link}")
        self.commit("2026-11-22", "log.md", msg="log")
        # a rotation commit is mechanical: the lines it adds are no entries
        self.log_line("2026-11-02", "an old entry about [[lgmech]]", rel="log-archive/2026.md")
        self.commit("2026-11-25", msg="brain rotate-log: 1 entries\n\nBrain-Mechanical: true")
        # `brain mv` rewrites links elsewhere (a log line among them): no
        # activity for the pages rewritten, but an entry beside a rewrite counts
        self.ok("mv", "other", "projects/other2", extra=tclock("2026-11-26"))
        self.assertIn("[[other2]]", self.read(P + "linker.md"))
        self.assertIn("[[other2]]", self.read(P + "lglink.md"))
        self.assertIn("made [[other2]]", self.read("log.md"))
        self.log_line("2026-11-26", "called the vendor about [[lglink]], contract signed")
        lglink_sha = self.commit("2026-11-26")
        # renames: exact, with a non-substantive edit (paired), with an edit
        self.sb.git(self.store, "mv", P + "ren-exact.md", "archive/ren-exact.md")
        self.commit("2026-11-27")
        self.sb.git(self.store, "mv", P + "ren-ws.md", P + "ren-ws2.md")
        self.replace(P + "ren-ws2.md", "progress on ren-ws", "progress on ren-ws   ")
        self.commit("2026-11-28")
        self.sb.git(self.store, "mv", P + "ren-edit.md", P + "ren-edit2.md")
        self.append(P + "ren-edit2.md", "more\n")
        self.commit("2026-11-29")
        # a merge commit is skipped, and the merged commits are read
        self.sb.git(self.store, "checkout", "-q", "-b", "side")
        self.append(P + "merged.md", "side work\n")
        self.commit("2026-12-02")
        self.sb.git(self.store, "checkout", "-q", "main")
        self.append(P + "filler.md", "main work\n")
        self.commit("2026-12-03")
        self.sb.git(self.store, "-c", "core.hooksPath=/dev/null", "merge", "-q", "--no-ff",
                    "-m", "store: 1 file", "side",
                    extra={**tclock("2026-12-04"), **git_dates("2026-12-04")})
        # the author date survives a rebase
        self.sb.git(self.store, "checkout", "-q", "-b", "side2")
        self.append(P + "rebased.md", "side work\n")
        self.commit("2026-12-05")
        self.sb.git(self.store, "checkout", "-q", "main")
        self.append(P + "filler.md", "more main work\n")
        self.commit("2026-12-06")
        self.sb.git(self.store, "checkout", "-q", "side2")
        self.sb.git(self.store, "-c", "core.hooksPath=/dev/null", "rebase", "-q", "main",
                    extra={**tclock("2026-12-07"), "GIT_COMMITTER_DATE": "2026-12-07T10:00:00+01:00"})
        self.sb.git(self.store, "checkout", "-q", "main")
        self.sb.git(self.store, "merge", "-q", "--ff-only", "side2")
        last = self.sb.git(self.store, "log", "-1", "--format=%as %cs").stdout.split()
        self.assertEqual(last, ["2026-12-05", "2026-12-07"])
        # the area's child is worked on
        self.append(P + "c1.md", "moving\n")
        self.commit("2026-12-08")
        # a rotation moves lines between log files: whatever the commit's
        # message, moved lines are no entries, and a new line beside them is
        r = self.ok("rotate-log", "--force", "--keep", "1", extra=tclock("2026-12-08"))
        self.assertIn("rotated", r.stdout)
        self.log_line("2026-12-08", "called about [[beside]]")
        self.commit("2026-12-08", "log.md", "log-archive", msg="store: 2 files")
        archive = self.read("log-archive/2026.md")
        self.put("log-archive/2025.md", archive)
        (self.store / "log-archive" / "2026.md").unlink()
        self.commit(TODAY, msg="store: 2 files")
        # `brain commit` with the message rotate-log names adds the trailer
        r = self.ok("rotate-log", "--force", "--keep", "1")
        cmd = next(ln for ln in r.stdout.splitlines() if ln.startswith("commit with:"))
        self.assertIn("brain rotate-log: 1 entries", cmd)
        self.ok("commit", "-m", "brain rotate-log: 1 entries", "log.md", "log-archive/2026.md",
                extra=git_dates(TODAY))
        body = self.sb.git(self.store, "log", "-1", "--format=%B").stdout
        self.assertEqual(body.strip(), "brain rotate-log: 1 entries\n\nBrain-Mechanical: true")
        # uncommitted: a frontmatter-only change is no activity, a body change is today's
        self.replace(P + "fmonly.md", "verified: 2026-11-01", f"verified: {TODAY}")
        self.append(P + "draft.md", "draft\n")

        doc = json.loads(self.ok("activity", "--json").stdout)
        self.assertEqual(doc["clock"]["state"], "ok")
        pages = doc["pages"]
        want = {
            "body": "2026-11-20", "stamps": "2026-11-01", "status": "2026-11-15",
            "linker": "2026-11-01", "other2": "2026-11-01", "mech": "2026-11-01",
            "fmonly": "2026-11-01", "draft": TODAY, "merged": "2026-12-02",
            "rebased": "2026-12-05", "ren-ws2": "2026-11-10", "ren-edit2": "2026-11-29",
            "lgonly": "2026-11-20", "lgfm": "2026-11-01", "lgbody": "2026-11-20",
            "lgreflow": "2026-11-20", "lgarch": "2026-11-21", "lglabel": "2026-11-22",
            "lgheading": "2026-11-22", "lgpath": "2026-11-22", "lgmech": "2026-11-01",
            "lglink": "2026-11-26", "beside": "2026-12-08", "c1": "2026-12-08",
        }
        for stem, date in want.items():
            with self.subTest(page=stem):
                self.assertEqual(pages[f"{P}{stem}.md"]["date"], date, pages[f"{P}{stem}.md"])
        with self.subTest(page="archive/ren-exact"):
            self.assertEqual(pages["archive/ren-exact.md"]["date"], "2026-11-10")
        with self.subTest("the evidence names the commit, a log entry, an uncommitted change"):
            self.assertIn(body_sha[:7], pages[P + "body.md"]["evidence"])
            self.assertIn("log", pages[P + "lgonly.md"]["evidence"])
            self.assertIn(lgonly_sha[:7], pages[P + "lgonly.md"]["evidence"])
            self.assertEqual(pages[P + "lglink.md"]["evidence"],
                             f"log entry in commit {lglink_sha[:7]}")
            self.assertEqual(pages[P + "draft.md"]["evidence"], "uncommitted change")
        with self.subTest("an area is dated by its descendants; neither it nor a blocked page "
                          "is quiet"):
            day = json.loads(self.ok("day", "--json").stdout)
            self.assertEqual(day["sources"]["clock"],
                             {"state": "ok", "kind": "activity", "detail": None})
            quiet = {i["id"] for i in day["sections"]["quiet"]}
            self.assertFalse(quiet & {"areas/a1.md", "goals/g1.md", P + "c1.md", P + "b1.md"},
                             quiet)
            self.assertIn(P + "stamps.md", quiet)            # quiet by the clock, 38 days
            act = self.activity("a1")
            self.assertEqual(act["date"], "2026-12-08")
            self.assertIn("c1", act["evidence"])

    def test_reading_the_working_tree_never_writes_the_index(self):
        # The clock runs detached after commits and in the hooks: if it took
        # index.lock (the `git diff` porcelain does, to refresh a stat-dirty
        # entry, --no-optional-locks or not), a concurrent `git add` would fail.
        self.page()
        self.commit("2026-11-01")
        page = self.store / "projects/px.md"
        later = page.stat().st_mtime + 120
        os.utime(page, (later, later))                  # stat-dirty, content unchanged
        index = self.store / ".git" / "index"
        before = index.read_bytes()
        self.ok("day", "--json")
        self.ok("activity", "--json")
        self.assertEqual(index.read_bytes(), before)
        self.assertEqual(self.date(), "2026-11-01")
        self.assertEqual(index.read_bytes(), before)


class Degraded(History):
    @budget(5, "two commits over git-crypt, a shallow clone unlocked with its key, then four "
               "reads over decrypting reads")
    def test_a_shallow_clone_gives_clock_and_says_so(self):
        """A page worked on yesterday, created 69 days ago: quiet only to the
        shallow clone's `created`-only clock, which every reader names."""
        self.page(created="2026-10-01")
        self.commit("2026-10-01")
        self.append("projects/px.md", "x\n")
        self.commit("2026-12-08")
        shallow = self.sb.root / "shallow"
        self.sb.run([self.git_bin, "clone", "-q", "--depth", "1", f"file://{self.store}",
                     shallow], check=True)
        self.ok("encrypt", "--unlock", "--key-file", self.sb.root / "keys" / "act.key",
                extra={"BRAIN_DIR": str(shallow)})
        there = {"BRAIN_DIR": str(shallow)}
        with self.subTest("health: the clock token"):
            doc = json.loads(self.b("health", "--no-fetch", "--json", extra=there).stdout)
            self.assertIn("clock", [t["key"] for t in doc["tokens"]])
            self.assertEqual(doc["sources"]["clock"]["state"], "degraded")
            self.assertIn("shallow", doc["sources"]["clock"]["detail"])
        with self.subTest("review: the notice above the quiet list"):
            out = self.ok("review", extra=there).stdout
            self.assertIn("activity clock degraded (shallow clone", out)
            self.assertIn("`created` only", out)
            self.assertIn("git fetch --unshallow", out)
            self.assertLess(out.index("clock degraded"), out.index("Gone quiet"))
            doc = json.loads(self.ok("review", "--json", extra=there).stdout)
            self.assertEqual(doc["clock"]["state"], "degraded")
        with self.subTest("q --stale: quiet in the clone, with the notice; not in the store"):
            r = self.ok("q", "--stale", "30", extra=there)
            self.assertIn("px", r.stdout)
            self.assertIn("activity clock degraded (shallow clone", r.stderr)
            self.assertIn("`created` only", r.stderr)
            full = self.ok("q", "--stale", "30")
            self.assertNotIn("clock degraded", full.stderr)
            self.assertNotIn("px", full.stdout)

    def git_shim(self, name, verb, action):
        """BRAIN_GIT: real git, except that `verb` runs `action` instead."""
        shim = self.sb.root / name
        shim.write_text(f'#!/bin/sh\nfor a in "$@"; do [ "$a" = {verb} ] && {action}; done\n'
                        f'exec "{self.git_bin}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        return {"BRAIN_GIT": str(shim)}

    def failing(self, verb):
        return self.git_shim(f"git-no-{verb}", verb,
                             f'{{ echo "fatal: simulated {verb} failure" >&2; exit 128; }}')

    @budget(4, "one commit over git-crypt, then nine reads through git shims that hang or fail")
    def test_a_git_that_hangs_or_fails_degrades_the_clock(self):
        self.page(created="2026-11-01")
        self.commit("2026-11-20")
        with self.subTest("a git slower than the budget"):
            # A test lifts the clock's budget (ACTIVITY_BUDGET: a loaded machine
            # must not degrade a result) unless BRAIN_TEST_CLOCK_BUDGET names one.
            # This one names a small one: whichever read overruns it (the hanging
            # `log`, or an earlier one on a loaded machine), the clock degrades the
            # same way, so the answer does not depend on the load.
            slow = self.git_shim("slowgit", "log", "exec sleep 60")
            t0 = time.monotonic()
            r = self.b("day", "--json", extra={**slow, "BRAIN_TEST_CLOCK_BUDGET": "0.3"})
            elapsed = time.monotonic() - t0
            doc = json.loads(r.stdout)
            self.assertLess(elapsed, 20, "the budget did not hold")     # loose: parallel load
            self.assertEqual(doc["sources"]["clock"]["state"], "degraded")
            self.assertIn("time budget exceeded (0.3 s)", doc["sources"]["clock"]["detail"])
            self.assertIn("clock", [t["key"] for t in doc["tokens"]])
            self.assertEqual(self.cache_files(), [])
        with self.subTest("a failing git log: every reader degrades, and no cache is written"):
            env = self.failing("log")
            doc = json.loads(self.ok("day", "--json", extra=env).stdout)
            clock = doc["sources"]["clock"]
            self.assertEqual((clock["state"], clock["kind"]), ("degraded", "activity"))
            self.assertTrue(clock["detail"].startswith("git log: "), clock["detail"])
            self.assertIn("simulated log failure", clock["detail"])
            self.assertIn("clock", [t["key"] for t in doc["tokens"]])
            pages = json.loads(self.ok("activity", "--json", extra=env).stdout)["pages"]
            self.assertEqual(pages["projects/px.md"], {"date": "2026-11-01", "evidence": "created"})
            r = self.b("activity", "--warm", extra=env)
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertIn("brain activity: clock degraded: git log: ", r.stderr)
            r = self.ok("activity", extra=env)
            self.assertIn("clock degraded: git log: ", r.stderr)
            self.assertIn("2026-11-01  projects/px.md  (created)", r.stdout)
            self.assertEqual(self.cache_files(), [])
        with self.subTest("a failing git diff-index: degraded, the history's cache written"):
            # The history read succeeded before the working-tree read failed,
            # so its cache (history only, valid) is written; the dates still
            # fall back to `created` for this run.
            doc = json.loads(self.ok("day", "--json", extra=self.failing("diff-index")).stdout)
            clock = doc["sources"]["clock"]
            self.assertEqual(clock["state"], "degraded")
            self.assertTrue(clock["detail"].startswith("git diff-index: "), clock["detail"])
            self.assertEqual(len(self.cache_files()), 1)
        with self.subTest("git works again: the history dates the page"):
            self.assertEqual(self.date(), "2026-11-20")


class Cache(History):
    def setUp(self):
        super().setUp()
        self.page()
        self.commit("2026-11-01")
        self.append("projects/px.md", "second\n")
        self.commit("2026-11-10")

    def mark(self, f):
        """A date only the cache has, for a read that reuses it to show."""
        doc = json.loads(f.read_text(encoding="utf-8"))
        doc["dates"]["projects/px.md"][0] = "2026-11-30"
        f.write_text(json.dumps(doc), encoding="utf-8")

    @budget(5, "three commits, then a real `brain sync` (its commit through the gate and the "
               "full warm) and three reads, over git-crypt")
    def test_sync_warms_it_and_reads_reuse_extend_or_recompute_it(self):
        (self.store / ".brain-version").write_text(
            f"{load_brain().TEMPLATE_VERSION - 1}\n", encoding="utf-8")
        self.commit("2026-11-12", ".brain-version")
        self.ok("sync")
        with self.subTest("sync's commit is mechanical, and sync warms the cache"):
            body = self.sb.git(self.store, "log", "-1", "--format=%B").stdout
            self.assertIn("Brain-Mechanical: true", body)
            (f,) = self.cache_files()
        with self.subTest("the cache holds ids and dates only"):
            self.assertRegex(f.name, r"^activity-v\d+\.json$")
            text = f.read_text(encoding="utf-8")
            doc = json.loads(text)
            self.assertEqual(set(doc), {"algo", "paths", "head", "pages", "dates"})
            for word in ("work notes", "second", "PX"):
                self.assertNotIn(word, text)
            self.assertEqual(doc["head"], self.sb.git(self.store, "rev-parse", "HEAD").stdout.strip())
        self.mark(f)
        with self.subTest("reused at the same head"):
            self.assertEqual(self.date(), "2026-11-30")
        with self.subTest("extended after a new commit: older commits are not re-read"):
            self.page("projects/other.md", created="2026-12-01")
            self.commit("2026-12-01")
            self.assertEqual(self.date(), "2026-11-30")
        with self.subTest("recomputed after a reset"):
            self.sb.git(self.store, "reset", "-q", "--hard", "HEAD~1")
            self.assertEqual(self.date(), "2026-11-10")

    def test_recomputed_after_an_algo_bump_or_a_change_of_the_paths_read(self):
        env = {**self.sb.env, **self.env}

        def dates(change=None):
            with mock.patch.dict(os.environ, env, clear=True):
                b = load_brain()
                if change:
                    change(b)
                pages = [b.parse_page(p) for p in b.all_pages()]
                return b._activity(pages, b._default_config(), b._today(), budget=None).dates
        self.assertEqual(dates()["projects/px.md"][0], "2026-11-10")     # writes the cache
        (f,) = self.cache_files()
        self.mark(f)
        self.assertEqual(dates()["projects/px.md"][0], "2026-11-30", "the cache is not reused")

        def bump(b):
            b.ACTIVITY_ALGO += 1
        with self.subTest("an ALGO bump: a cache file of its own"):
            self.assertEqual(dates(bump)["projects/px.md"][0], "2026-11-10")
            self.assertEqual(len(self.cache_files()), 2)

        def bucket(b):
            # a bucket added later must not reuse a cache that never read its history
            b._CLOCK_PATHS = (*b._CLOCK_PATHS, "newbucket")
        with self.subTest("a path added to those read"):
            self.assertEqual(dates(bucket)["projects/px.md"][0], "2026-11-10")
            self.assertIn("newbucket", json.loads(f.read_text(encoding="utf-8"))["paths"])
        with self.subTest("blobs keep their order and fail closed"):
            a = self.sb.git(self.store, "rev-parse", "HEAD:projects/px.md").stdout.strip()
            b_ = self.sb.git(self.store, "rev-parse", "HEAD~1:projects/px.md").stdout.strip()
            with mock.patch.dict(os.environ, env, clear=True):
                b = load_brain()
                got = b._blobs([(a, "projects/px.md"), (b_, "projects/px.md"),
                                (a, "projects/px.md")])
                self.assertEqual(list(got), [a, b_])
                self.assertIn(b"second", got[a])
                self.assertNotIn(b"second", got[b_])
                with self.assertRaises(b.GitReadError):
                    b._blobs([("0" * 40, "projects/px.md")])


class Warming(History):
    def test_the_post_commit_hook_starts_a_detached_warm(self):
        """The real detached start (`_run(..., detach=True)`): the hook's own
        command and environment, in a session of its own with no pipes. A
        wrapper around that command reports through a FIFO once the warm has
        exited, and the test blocks on reading it: an event, not a poll."""
        self.page()
        self.commit("2026-11-01")
        self.assertEqual(self.cache_files(), [])
        fifo = self.sb.root / "warm.fifo"
        os.mkfifo(fifo)
        got = []

        def read():
            with open(fifo, encoding="utf-8") as f:
                got.append(f.read())
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        # BRAIN_TEST_WARM: under BRAIN_TEST=1 the hook starts no warm otherwise
        env = {**self.sb.env, **self.env, "BRAIN_T_MARK": "passed-through",
               "BRAIN_TEST_WARM": "1"}
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            real = b._self_command()
            b._self_command = lambda: [sys.executable, "-c", WARM_REPORTER, str(fifo), *real]
            self.assertEqual(b._hook_post_commit([]), 0)
        reader.join(60)
        if reader.is_alive():       # release the reader before failing
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
            reader.join(5)
            self.fail("the detached warm never reported back")
        report = json.loads(got[0])
        self.assertEqual(report, {"own_session": True, "stdin_null": True,
                                  "stdout_null": True, "mark": "passed-through",
                                  "argv_tail": ["activity", "--warm"], "code": 0})
        self.assertEqual(len(self.cache_files()), 1)


if __name__ == "__main__":
    unittest.main()
