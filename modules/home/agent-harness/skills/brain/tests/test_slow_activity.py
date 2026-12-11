"""Slow tier: the activity clock (design M6) on real git histories with fixed
author dates. What dates a page (a body or status change, a log line naming it,
an uncommitted change, `created`) and what does not (other frontmatter, a link
rewrite, a mechanical commit, a merge commit, the committer date), the clock's
own rename pairing, the degraded cases (a shallow clone, a git slower than the
budget), the cache (`.git/brain/activity-v<ALGO>.json`: reused, recomputed after
a reset and an ALGO bump, never holding page text), the per-kind quiet rules end
to end, and who warms the cache (`brain activity --warm`, the post-commit hook,
`brain sync`). Commits here skip the hooks (core.hooksPath=/dev/null) unless a
test is about a hook, so no background warm races a test's own cache checks."""

from __future__ import annotations

import json
import os
import shutil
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

    def put(self, rel, text, newline=None):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline=newline) as f:
            f.write(text)
        return p

    def read(self, rel):
        return (self.store / rel).read_text(encoding="utf-8")

    def append(self, rel, text):
        self.put(rel, self.read(rel) + text)

    def replace(self, rel, old, new):
        t = self.read(rel)
        self.assertIn(old, t)
        self.put(rel, t.replace(old, new, 1))

    def commit(self, date, *paths, msg="store: 1 file", hooks=False, extra=None):
        """Stage `paths` (everything when none) and commit at `date` (author and
        committer). Without `hooks` git runs none (no gate, no background warm)."""
        self.sb.git(self.store, "add", "-A", "--", *(paths or ["."]))
        pre = [] if hooks else ["-c", "core.hooksPath=/dev/null"]
        self.sb.git(self.store, *pre, "commit", "-q", "--allow-empty", "-m", msg,
                    extra={**tclock(date), **git_dates(date), **(extra or {})})
        return self.sb.git(self.store, "rev-parse", "HEAD").stdout.strip()

    def log_line(self, date, text, rel="log.md"):
        """A log entry placed newest-first, as `brain log` places it."""
        p = self.store / rel
        old = p.read_text(encoding="utf-8") if p.exists() else None
        self.put(rel, load_brain()._log_insert(old, f"- {date} — {text}"))

    def page(self, rel="projects/px.md", created="2026-11-01", **kw):
        self.put(rel, fm("PX", created=created, **kw) + "\nwork notes\n")

    # -- reading it -----------------------------------------------------------

    def b(self, *args, extra=None, **kw):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})}, **kw)

    def ok(self, *args, extra=None):
        r = self.b(*args, extra=extra)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def activity(self, ref="px", today=TODAY):
        doc = json.loads(self.ok("config", "--page", ref, "--json",
                                 extra={"BRAIN_TODAY": today}).stdout)
        return doc["activity"]

    def date(self, ref="px", today=TODAY):
        return self.activity(ref, today)["date"]

    def all_dates(self):
        return json.loads(self.ok("activity", "--json").stdout)["pages"]

    def cache_files(self):
        d = self.store / ".git" / "brain"
        return sorted(d.glob("activity-v*.json")) if d.is_dir() else []


class WhatCounts(History):
    def test_a_body_edit_dates_activity_and_created_is_the_floor(self):
        self.page()
        self.commit("2026-11-01")
        self.assertEqual(self.date(), "2026-11-01")
        self.append("projects/px.md", "more notes\n")
        sha = self.commit("2026-11-20")
        act = self.activity()
        self.assertEqual(act["date"], "2026-11-20")
        self.assertIn(sha[:7], act["evidence"])
        self.assertEqual(act["clock"], "ok")

    def test_stamps_and_other_frontmatter_do_not(self):
        self.page()
        self.commit("2026-11-01")
        for date, (k, v) in (("2026-11-10", ("verified", "2026-11-10")),
                             ("2026-11-11", ("next", "call them")),
                             ("2026-11-12", ("due", "2027-01-01"))):
            self.ok("set", "px", k, v, extra={"BRAIN_TODAY": date})
            self.commit(date)
        self.assertEqual(self.date(), "2026-11-01")

    def test_the_status_line_counts(self):
        self.page()
        self.commit("2026-11-01")
        self.ok("set", "px", "status", "blocked", extra={"BRAIN_TODAY": "2026-11-15"})
        self.commit("2026-11-15")
        self.assertEqual(self.date(), "2026-11-15")

    def test_a_link_rewrite_by_mv_elsewhere_does_not(self):
        self.put("projects/other.md", fm("Other", created="2026-11-01"))
        self.page()
        self.append("projects/px.md", "See [[other]].\n")
        self.commit("2026-11-01")
        self.log_line("2026-11-01", "made [[other]]")
        self.commit("2026-11-01")
        self.ok("mv", "other", "projects/other2", extra={"BRAIN_TODAY": "2026-11-20"})
        self.assertIn("[[other2]]", self.read("projects/px.md"))
        self.assertIn("[[other2]]", self.read("log.md"))          # a rewritten log line is no entry
        self.commit("2026-11-20")
        self.assertEqual(self.date(), "2026-11-01")
        self.assertEqual(self.date("other2"), "2026-11-01")

    def test_mechanical_commits_do_not(self):
        self.page()
        self.commit("2026-11-01")
        self.append("projects/px.md", "synced line\n")
        self.commit("2026-11-10", msg="brain sync: mechanical refresh (v19 → v20)")
        self.append("projects/px.md", "trailer line\n")
        self.commit("2026-11-11", msg="store: 1 file\n\nBrain-Mechanical: true")
        self.assertEqual(self.date(), "2026-11-01")

    def test_an_uncommitted_body_change_dates_today(self):
        self.page()
        self.commit("2026-11-01")
        self.replace("projects/px.md", "verified: 2026-11-01", "verified: 2026-12-09")
        self.assertEqual(self.date(), "2026-11-01")                 # frontmatter only
        self.append("projects/px.md", "draft\n")
        act = self.activity()
        self.assertEqual((act["date"], act["evidence"]), (TODAY, "uncommitted change"))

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

    def test_the_author_date_survives_a_rebase(self):
        self.page()
        self.commit("2026-11-01")
        self.sb.git(self.store, "checkout", "-q", "-b", "side")
        self.append("projects/px.md", "side work\n")
        self.commit("2026-11-03")
        self.sb.git(self.store, "checkout", "-q", "main")
        self.put("projects/other.md", fm("Other", created="2026-11-04"))
        self.commit("2026-11-04")
        self.sb.git(self.store, "checkout", "-q", "side")
        self.sb.git(self.store, "-c", "core.hooksPath=/dev/null", "rebase", "-q", "main",
                    extra={**tclock("2026-12-07"), "GIT_COMMITTER_DATE": "2026-12-07T10:00:00+01:00"})
        last = self.sb.git(self.store, "log", "-1", "--format=%as %cs").stdout.split()
        self.assertEqual(last, ["2026-11-03", "2026-12-07"])
        self.assertEqual(self.date(), "2026-11-03")

    def test_a_merge_commit_is_skipped_and_the_merged_commits_are_read(self):
        self.page()
        self.commit("2026-11-01")
        self.sb.git(self.store, "checkout", "-q", "-b", "side")
        self.append("projects/px.md", "side work\n")
        self.commit("2026-11-03")
        self.sb.git(self.store, "checkout", "-q", "main")
        self.put("projects/other.md", fm("Other", created="2026-11-04"))
        self.commit("2026-11-04")
        self.sb.git(self.store, "-c", "core.hooksPath=/dev/null", "merge", "-q", "--no-ff",
                    "-m", "store: 1 file", "side",
                    extra={**tclock("2026-11-06"), **git_dates("2026-11-06")})
        self.assertEqual(self.date(), "2026-11-03")


class LogEntries(History):
    def setUp(self):
        super().setUp()
        self.page()
        self.commit("2026-11-01")

    def test_a_log_only_commit_counts_on_its_author_date(self):
        self.log_line("2026-01-01", "called the vendor about [[px]]")   # the heading is not the date
        sha = self.commit("2026-11-20", "log.md", msg="log")
        act = self.activity()
        self.assertEqual(act["date"], "2026-11-20")
        self.assertIn("log", act["evidence"])
        self.assertIn(sha[:7], act["evidence"])

    def test_with_a_body_change_it_counts(self):
        self.append("projects/px.md", "decided\n")
        self.log_line("2026-11-20", "decided [[px]]")
        self.commit("2026-11-20")
        self.assertEqual(self.date(), "2026-11-20")

    def test_with_a_frontmatter_only_change_it_does_not(self):
        self.ok("set", "px", "verified", "2026-11-20", extra={"BRAIN_TODAY": "2026-11-20"})
        self.log_line("2026-11-20", "weekly review: [[px]]")
        self.commit("2026-11-20")
        self.assertEqual(self.date(), "2026-11-01")

    def test_with_a_body_link_rewrite_it_counts(self):
        # Only a frontmatter-only change drops the entry: a link `brain mv`
        # rewrote in the body is no work by itself, but the entry is.
        self.put("projects/qa.md", fm("QA", created="2026-11-01"))
        self.append("projects/px.md", "see [[qa]] for the contract\n")
        self.commit("2026-11-01")
        self.ok("mv", "qa", "projects/qb", extra={"BRAIN_TODAY": "2026-12-05"})
        self.assertIn("[[qb]]", self.read("projects/px.md"))
        self.log_line("2026-12-05", "called the vendor about [[px]], contract signed")
        sha = self.commit("2026-12-05")
        act = self.activity()
        self.assertEqual(act["date"], "2026-12-05")
        self.assertEqual(act["evidence"], f"log entry in commit {sha[:7]}")

    def test_with_a_body_reflow_it_counts(self):
        self.replace("projects/px.md", "work notes\n", "work   notes\n\n")
        self.log_line("2026-11-20", "tidied [[px]] after the call")
        self.commit("2026-11-20")
        self.assertEqual(self.date(), "2026-11-20")

    def test_log_archive_lines_count(self):
        self.log_line("2026-11-21", "archived mention of [[px]]", rel="log-archive/2026.md")
        self.commit("2026-11-21")
        self.assertEqual(self.date(), "2026-11-21")

    def test_labelled_heading_and_path_links_resolve(self):
        for date, link in (("2026-11-21", "[[px|the project]]"), ("2026-11-22", "[[px#Notes]]"),
                           ("2026-11-23", "[[projects/px]]")):
            self.log_line(date, f"about {link}")
            self.commit(date, "log.md", msg="log")
            self.assertEqual(self.date(), date, link)

    def test_a_rotation_is_mechanical(self):
        self.log_line("2026-11-02", "an old entry about [[px]]", rel="log-archive/2026.md")
        self.commit("2026-11-25", msg="brain rotate-log: 1 entries\n\nBrain-Mechanical: true")
        self.assertEqual(self.date(), "2026-11-01")


class Rotation(History):
    """Lines a rotation moves from log.md into log-archive/ are not new entries,
    whatever the commit's message: the clock pools the lines a commit removes
    from every log file before it counts what it adds (design M6 (c))."""

    def setUp(self):
        super().setUp()
        self.page()
        self.commit("2026-11-01")
        self.log_line("2026-11-02", "first [[px]]")
        self.log_line("2026-11-03", "second [[px]]")
        self.commit("2026-11-03", "log.md", msg="log")
        self.assertEqual(self.date(), "2026-11-03")
        self.ok("rotate-log", "--force", "--keep", "1", extra=tclock("2026-12-08"))
        self.assertTrue((self.store / "log-archive" / "2026.md").exists())

    @budget(2.5, "a `brain commit` through the real gate and the hooks (about 1 s over git-crypt), then an activity read")
    def test_brain_commit_with_its_generated_message(self):
        # With the store's hooks (the gate must be there); the background warm
        # only computes what the next read computes anyway.
        r = self.ok("commit", "log.md", "log-archive/", extra={**tclock("2026-12-08"),
                                                               **git_dates("2026-12-08")})
        body = self.sb.git(self.store, "log", "-1", "--format=%B").stdout
        self.assertNotIn("Brain-Mechanical", body, r.stdout)
        self.assertEqual(self.date(), "2026-11-03")

    def test_a_raw_git_commit(self):
        self.commit("2026-12-08", "log.md", "log-archive", msg="store: 2 files")
        self.assertEqual(self.date(), "2026-11-03")

    def test_a_deleted_log_file_moved_into_the_archive(self):
        self.commit("2026-12-08", "log.md", "log-archive", msg="store: 2 files")
        archive = self.read("log-archive/2026.md")
        self.put("log-archive/2025.md", archive)
        (self.store / "log-archive" / "2026.md").unlink()
        self.commit("2026-12-09", msg="store: 2 files")
        self.assertEqual(self.date(), "2026-11-03")

    def test_a_new_line_beside_a_rotation_still_counts(self):
        self.log_line("2026-12-08", "called about [[px]]")
        self.commit("2026-12-08", "log.md", "log-archive", msg="store: 2 files")
        self.assertEqual(self.date(), "2026-12-08")


class Renames(History):
    def setUp(self):
        super().setUp()
        self.page()
        self.commit("2026-11-01")
        self.append("projects/px.md", "progress\n")
        self.commit("2026-11-10")

    def test_an_exact_rename_keeps_the_date(self):
        self.sb.git(self.store, "mv", "projects/px.md", "archive/px.md")
        self.commit("2026-11-20")
        self.assertEqual(self.date("archive/px"), "2026-11-10")

    def test_a_rename_with_a_non_substantive_edit_is_paired(self):
        self.sb.git(self.store, "mv", "projects/px.md", "projects/py.md")
        self.replace("projects/py.md", "progress", "progress   ")
        self.commit("2026-11-20")
        self.assertEqual(self.date("py"), "2026-11-10")

    def test_a_rename_with_edits_dates_the_new_path(self):
        self.ok("mv", "px", "projects/py", extra={"BRAIN_TODAY": "2026-11-20"})
        self.append("projects/py.md", "more\n")
        self.commit("2026-11-20")
        self.assertEqual(self.date("py"), "2026-11-20")


class Degraded(History):
    @budget(2.5, "two commits over git-crypt (about 1 s each would be the tier's budget alone), "
                 "a shallow clone unlocked with its key, then `brain health`")
    def test_a_shallow_clone_gives_clock(self):
        self.page()
        self.commit("2026-11-01")
        self.append("projects/px.md", "x\n")
        self.commit("2026-11-02")
        shallow = self.shallow_clone()
        r = self.b("health", "--no-fetch", "--json", extra={"BRAIN_DIR": str(shallow)})
        doc = json.loads(r.stdout)
        self.assertIn("clock", [t["key"] for t in doc["tokens"]])
        self.assertEqual(doc["sources"]["clock"]["state"], "degraded")
        self.assertIn("shallow", doc["sources"]["clock"]["detail"])

    def shallow_clone(self):
        """A depth-1 clone of the store, unlocked with the store's key."""
        shallow = self.sb.root / "shallow"
        self.sb.run([self.git_bin, "clone", "-q", "--depth", "1", f"file://{self.store}",
                     shallow], check=True)
        self.ok("encrypt", "--unlock", "--key-file", self.sb.root / "keys" / "act.key",
                extra={"BRAIN_DIR": str(shallow)})
        return shallow

    def quiet_shallow(self):
        """A page worked on yesterday, created 69 days ago, in a shallow clone."""
        self.page(created="2026-10-01")
        self.commit("2026-10-01")
        self.append("projects/px.md", "x\n")
        self.commit("2026-12-08")
        return self.shallow_clone()

    @budget(3, "two commits over git-crypt, a shallow clone unlocked with its key, then three "
               "`brain review` runs over decrypting reads")
    def test_review_says_the_clock_is_degraded(self):
        shallow = self.quiet_shallow()
        full = self.ok("review").stdout
        self.assertNotIn("clock degraded", full)
        self.assertIn("Gone quiet (0)", full)
        out = self.ok("review", extra={"BRAIN_DIR": str(shallow)}).stdout
        self.assertIn("activity clock degraded (shallow clone", out)
        self.assertIn("`created` only", out)
        self.assertIn("git fetch --unshallow", out)
        self.assertLess(out.index("clock degraded"), out.index("Gone quiet"))
        doc = json.loads(self.ok("review", "--json", extra={"BRAIN_DIR": str(shallow)}).stdout)
        self.assertEqual(doc["clock"]["state"], "degraded")
        self.assertIn("shallow", doc["clock"]["detail"])

    @budget(2.5, "two commits over git-crypt, a shallow clone unlocked with its key, then two "
                 "`brain q` runs over decrypting reads")
    def test_q_stale_says_the_clock_is_degraded(self):
        shallow = self.quiet_shallow()
        full = self.ok("q", "--stale", "30")
        self.assertNotIn("clock degraded", full.stderr)
        self.assertNotIn("px", full.stdout)
        r = self.ok("q", "--stale", "30", extra={"BRAIN_DIR": str(shallow)})
        self.assertIn("px", r.stdout)
        self.assertIn("activity clock degraded (shallow clone", r.stderr)
        self.assertIn("`created` only", r.stderr)

    def test_a_slow_git_gives_clock_within_the_budget(self):
        # A test lifts the clock's budget (ACTIVITY_BUDGET: a loaded machine
        # must not degrade a result) unless BRAIN_TEST_CLOCK_BUDGET names one.
        # This one names a small one: whichever read overruns it (the hanging
        # `log`, or an earlier one on a loaded machine), the clock degrades the
        # same way, so the answer does not depend on the load.
        self.page()
        self.commit("2026-11-01")
        slow = self.sb.root / "slowgit"
        slow.write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = log ] && exec sleep 60; done\n'
                        f'exec "{self.git_bin}" "$@"\n', encoding="utf-8")
        slow.chmod(0o755)
        t0 = time.monotonic()
        r = self.b("day", "--json", extra={"BRAIN_GIT": str(slow),
                                           "BRAIN_TEST_CLOCK_BUDGET": "0.3"})
        elapsed = time.monotonic() - t0
        doc = json.loads(r.stdout)
        self.assertLess(elapsed, 20, "the budget did not hold")     # loose: parallel load
        self.assertEqual(doc["sources"]["clock"]["state"], "degraded")
        self.assertIn("time budget exceeded (0.3 s)", doc["sources"]["clock"]["detail"])
        self.assertIn("clock", [t["key"] for t in doc["tokens"]])
        self.assertEqual(self.cache_files(), [])

    def failing_git(self, verb):
        """BRAIN_GIT: real git, except that `verb` fails as git does (128)."""
        shim = self.sb.root / f"git-no-{verb}"
        shim.write_text(f'#!/bin/sh\nfor a in "$@"; do [ "$a" = {verb} ] && '
                        f'{{ echo "fatal: simulated {verb} failure" >&2; exit 128; }}; done\n'
                        f'exec "{self.git_bin}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        return {"BRAIN_GIT": str(shim)}

    def degraded(self, verb, detail):
        """The clock with `verb` failing: degraded with `detail`, the `clock`
        token, every date from `created`; then the same store with a working git."""
        self.page(created="2026-11-01")
        self.commit("2026-11-20")
        env = self.failing_git(verb)
        doc = json.loads(self.ok("day", "--json", extra=env).stdout)
        clock = doc["sources"]["clock"]
        self.assertEqual((clock["state"], clock["kind"]), ("degraded", "activity"))
        self.assertTrue(clock["detail"].startswith(detail), clock["detail"])
        self.assertIn(f"simulated {verb} failure", clock["detail"])
        self.assertIn("clock", [t["key"] for t in doc["tokens"]])
        pages = json.loads(self.ok("activity", "--json", extra=env).stdout)["pages"]
        self.assertEqual(pages["projects/px.md"], {"date": "2026-11-01", "evidence": "created"})
        r = self.b("activity", "--warm", extra=env)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn(f"brain activity: clock degraded: {detail}", r.stderr)
        r = self.ok("activity", extra=env)
        self.assertIn(f"clock degraded: {detail}", r.stderr)
        self.assertIn("2026-11-01  projects/px.md  (created)", r.stdout)
        return env

    def test_a_failing_git_log_degrades_the_clock_and_writes_no_cache(self):
        self.degraded("log", "git log: ")
        self.assertEqual(self.cache_files(), [])
        self.assertEqual(self.date(), "2026-11-20")              # git works again: history

    def test_a_failing_git_diff_index_degrades_the_clock(self):
        # The history read succeeded before the working-tree read failed, so
        # its cache (history only, valid) is written; the dates still fall
        # back to `created` for this run.
        self.degraded("diff-index", "git diff-index: ")
        self.assertEqual(len(self.cache_files()), 1)
        self.assertEqual(self.date(), "2026-11-20")

    def test_a_clean_store_is_silent(self):
        r = self.b("health", "--no-fetch", "--json")
        self.assertEqual((r.returncode, json.loads(r.stdout)["tokens"]), (0, []), r.stderr)


class QuietEndToEnd(History):
    def test_an_area_with_an_active_child_and_a_blocked_project_are_not_quiet(self):
        self.put("areas/a1.md", fm("A1", "area", created="2026-09-01"))
        self.put("goals/g1.md", fm("G1", "goal", created="2026-09-01", attention="focus",
                                   parent='"[[a1]]"'))
        self.put("projects/c1.md", fm("C1", created="2026-09-01", parent='"[[g1]]"'))
        self.put("projects/b1.md", fm("B1", created="2026-09-01", status="blocked"))
        self.commit("2026-09-01")
        self.append("projects/c1.md", "moving\n")
        self.commit("2026-12-08")
        doc = json.loads(self.ok("day", "--json").stdout)
        self.assertEqual(doc["sources"]["clock"], {"state": "ok", "kind": "activity", "detail": None})
        self.assertEqual(doc["sections"]["quiet"], [])
        self.assertEqual(self.date("a1"), "2026-12-08")
        self.assertIn("c1", self.activity("a1")["evidence"])


class Cache(History):
    def setUp(self):
        super().setUp()
        self.page()
        self.commit("2026-11-01")
        self.append("projects/px.md", "second\n")
        self.commit("2026-11-10")

    def warm(self):
        self.ok("activity", "--warm")
        (f,) = self.cache_files()
        return f, json.loads(f.read_text(encoding="utf-8"))

    def test_the_cache_holds_ids_and_dates_only(self):
        f, doc = self.warm()
        self.assertRegex(f.name, r"^activity-v\d+\.json$")
        self.assertEqual(set(doc), {"algo", "paths", "head", "pages", "dates"})
        text = f.read_text(encoding="utf-8")
        for word in ("work notes", "second", "PX"):
            self.assertNotIn(word, text)
        head = self.sb.git(self.store, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(doc["head"], head)

    def test_reused_then_recomputed_after_a_reset(self):
        f, doc = self.warm()
        doc["dates"]["projects/px.md"][0] = "2026-11-30"          # a marker only the cache has
        f.write_text(json.dumps(doc), encoding="utf-8")
        self.assertEqual(self.date(), "2026-11-30")
        self.sb.git(self.store, "reset", "-q", "--hard", "HEAD~1")
        self.assertEqual(self.date(), "2026-11-01")

    def test_incremental_after_a_new_commit(self):
        f, doc = self.warm()
        doc["dates"]["projects/px.md"][0] = "2026-11-30"
        f.write_text(json.dumps(doc), encoding="utf-8")
        self.put("projects/other.md", fm("Other", created="2026-12-01"))
        self.commit("2026-12-01")
        self.assertEqual(self.date(), "2026-11-30")              # older commits not re-read

    def test_recomputed_after_an_algo_bump(self):
        f, doc = self.warm()
        doc["dates"]["projects/px.md"][0] = "2026-11-30"
        f.write_text(json.dumps(doc), encoding="utf-8")
        env = {**self.sb.env, **self.env}
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            b.ACTIVITY_ALGO += 1
            pages = [b.parse_page(p) for p in b.all_pages()]
            act = b._activity(pages, b._default_config(), b._today(), budget=None)
        self.assertEqual(act.dates["projects/px.md"][0], "2026-11-10")
        self.assertEqual(len(self.cache_files()), 2)

    def test_recomputed_when_the_paths_read_change(self):
        # A bucket added later must not reuse a cache that never read its history.
        f, doc = self.warm()
        doc["dates"]["projects/px.md"][0] = "2026-11-30"
        f.write_text(json.dumps(doc), encoding="utf-8")
        env = {**self.sb.env, **self.env}
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            b._CLOCK_PATHS = (*b._CLOCK_PATHS, "newbucket")
            pages = [b.parse_page(p) for p in b.all_pages()]
            act = b._activity(pages, b._default_config(), b._today(), budget=None)
        self.assertEqual(act.dates["projects/px.md"][0], "2026-11-10")
        doc = json.loads(f.read_text(encoding="utf-8"))
        self.assertIn("newbucket", doc["paths"])

    def test_blobs_keep_order_and_fail_closed(self):
        env = {**self.sb.env, **self.env}
        a = self.sb.git(self.store, "rev-parse", "HEAD:projects/px.md").stdout.strip()
        b_ = self.sb.git(self.store, "rev-parse", "HEAD~1:projects/px.md").stdout.strip()
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            got = b._blobs([(a, "projects/px.md"), (b_, "projects/px.md"), (a, "projects/px.md")])
            self.assertEqual(list(got), [a, b_])
            self.assertIn(b"second", got[a])
            self.assertNotIn(b"second", got[b_])
            with self.assertRaises(b.GitReadError):
                b._blobs([("0" * 40, "projects/px.md")])


class Warming(History):
    def test_the_post_commit_hook_warms_the_cache(self):
        """The hook starts `brain activity --warm` detached (it must not hold up
        the commit): run that very command to completion instead of detached,
        so the test waits on it rather than polling for its file."""
        self.page()
        self.commit("2026-11-01")               # hooks skipped: no cache yet
        self.assertEqual(self.cache_files(), [])
        started = []
        # BRAIN_TEST_WARM: under BRAIN_TEST=1 the hook starts no warm otherwise
        env = {**self.sb.env, **self.env, "BRAIN_TEST_WARM": "1"}
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            real_run = b._run

            def run(cmd, timeout=None, **kw):
                if kw.pop("detach", False):
                    started.append(cmd)
                    return real_run(cmd, 60, **kw)
                return real_run(cmd, timeout, **kw)
            b._run = run
            self.assertEqual(b._hook_post_commit([]), 0)
        self.assertEqual([c[-2:] for c in started], [["activity", "--warm"]])
        self.assertEqual(len(self.cache_files()), 1)

    def test_the_detached_warm_runs_to_completion(self):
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

    @budget(3.5, "two commits, then a real `brain sync`: its commit through the gate (about 1 s each over git-crypt), and the full warm")
    def test_sync_commits_are_mechanical_and_warm_the_cache(self):
        self.page()
        self.commit("2026-11-01")
        (self.store / ".brain-version").write_text(
            f"{load_brain().TEMPLATE_VERSION - 1}\n", encoding="utf-8")
        self.commit("2026-11-02", ".brain-version")
        for f in self.cache_files():
            f.unlink()
        self.ok("sync")
        body = self.sb.git(self.store, "log", "-1", "--format=%B").stdout
        self.assertIn("Brain-Mechanical: true", body)
        self.assertTrue(self.cache_files())

    @budget(2, "two commits and a `brain rotate-log` commit, each through the gate (about 1 s a commit over git-crypt)")
    def test_a_rotate_log_commit_carries_the_trailer(self):
        self.page()
        self.commit("2026-11-01")
        self.log_line("2026-11-01", "first [[px]]")
        self.log_line("2026-11-02", "second [[px]]")
        self.commit("2026-11-02", "log.md", msg="log")
        r = self.ok("rotate-log", "--force", "--keep", "1")
        cmd = next(ln for ln in r.stdout.splitlines() if ln.startswith("commit with:"))
        self.assertIn("brain rotate-log: 1 entries", cmd)
        self.ok("commit", "-m", "brain rotate-log: 1 entries", "log.md", "log-archive/2026.md")
        body = self.sb.git(self.store, "log", "-1", "--format=%B").stdout
        self.assertEqual(body.strip(), "brain rotate-log: 1 entries\n\nBrain-Mechanical: true")


if __name__ == "__main__":
    unittest.main()
