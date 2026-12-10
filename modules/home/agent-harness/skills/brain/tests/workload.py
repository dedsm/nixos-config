"""Shared fixtures for the workload tests (`day`, `health`, the dstask reader,
horizon and milestones): a store directory without git, a fake dstask the CLI
reaches through BRAIN_DSTASK, page and task builders, and an in-process runner
that can replace the activity clock. Not a test module (the name does not match
the discovery pattern)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
from pathlib import Path
from unittest import mock

import fake_dstask
from fixture import TEMPLATES, SandboxCase, load_brain, quiet, tclock

DAY = "2026-12-09"
V = load_brain().TEMPLATE_VERSION          # the template version the CLI under test is at
NO_DATE = "0001-01-01T00:00:00Z"


def fm(title="T", kind="project", status="active", created="2026-12-01", extra="", tags=None,
       **fields):
    """A page: the schema's required fields plus `fields` (key=value, in order) and
    `extra` (raw frontmatter lines)."""
    f = {"title": title, "kind": kind, "status": status, "owner": "me", "created": created,
         "updated": created, "verified": created}
    if status == "active":
        f["started"] = created
    f.update(fields)                      # a field may replace a default (owner, updated)
    lines = [f"{k}: {v}" for k, v in f.items()]
    if tags:
        lines.append(f"tags: [{', '.join(tags)}]")
    return "---\n" + "\n".join(lines) + "\n" + extra + "---\n\n# " + title + "\n"


def task(uuid, tags=(), created="2026-12-04T10:00:00+01:00", due=NO_DATE, summary="a task",
         status="pending", n=1, project="", priority="P2"):
    """One dstask task as `dstask show-open --` prints it."""
    return {"uuid": uuid, "id": n, "status": status, "summary": summary, "notes": "",
            "tags": list(tags), "project": project, "priority": priority,
            "created": created, "resolved": NO_DATE, "due": due}


class WorkloadCase(SandboxCase):
    """A fast-tier store (the templates, no git) with a fake dstask wired in."""

    day = DAY

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, self.store)
        self.tasks_file = self.sb.root / "tasks.json"
        self.argv_log = self.sb.root / "dstask.argv"
        self.shims = {}
        self.env = {"BRAIN_DIR": str(self.store), **tclock(self.day),
                    "FAKE_DSTASK_ARGV": str(self.argv_log)}
        self.put(".brain-version", f"{V}\n")
        self.use_dstask("json")
        self.tasks([])

    # -- builders -----------------------------------------------------------

    def use_dstask(self, mode):
        if mode not in self.shims:
            self.shims[mode] = fake_dstask.install(self.sb.root / f"bin-{mode}", mode,
                                                   tasks=self.tasks_file)
        self.env["BRAIN_DSTASK"] = str(self.shims[mode])

    def tasks(self, items):
        self.tasks_file.write_text(json.dumps(items), encoding="utf-8")

    def config(self, text):
        (self.store / "brain.toml").write_text(text, encoding="utf-8")

    def put(self, rel, text):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def read(self, rel):
        return (self.store / rel).read_text(encoding="utf-8")

    def person(self, slug="pat-doe", extra=""):
        self.put(f"resources/{slug}.md", fm(slug, "resource", "active", tags=["person"],
                                            extra=extra))

    # -- running ------------------------------------------------------------

    def b(self, *args, extra=None):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})})

    def ok(self, *args, extra=None):
        r = self.b(*args, extra=extra)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def day_json(self, *args, extra=None):
        r = self.ok("day", "--json", *args, extra=extra)
        return json.loads(r.stdout)

    def health_json(self, *args, extra=None):
        r = self.b("health", "--no-fetch", "--json", *args, extra=extra)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return json.loads(r.stdout)

    def keys(self, doc, *, drop=("clock",)):
        """The sorted token keys of a day/health document, `clock` dropped (a
        fast-tier store has no git, so its activity clock is degraded)."""
        return sorted(t["key"] for t in doc["tokens"] if t["key"] not in drop)

    def inproc(self, *args, clock_ok=False, extra=None, setup=None):
        """Run the CLI in this process: (exit code, stdout, stderr). With
        `clock_ok` the activity clock reports `ok` and every page's activity is
        its `updated` date, so the clock token and the balance can be exercised;
        `setup(module)` may patch anything else first."""
        env = {**self.sb.env, **self.env, **(extra or {})}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            if clock_ok:
                def activity(pages, cfg, as_of, **kw):
                    dates = {b.rel(p.path): (str(p.fields.get("updated")), "test")
                             for p in pages}
                    return b.Activity("ok", None, dates)
                b._activity = activity
            if setup is not None:
                setup(b)
            code = 0
            with mock.patch.object(sys, "argv", ["brain", *map(str, args)]), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = b.main()
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue(), quiet(err.getvalue())

    def module(self):
        with mock.patch.dict(os.environ, {**self.sb.env, **self.env}, clear=True):
            return load_brain()


__all__ = ["DAY", "NO_DATE", "V", "WorkloadCase", "fm", "task", "Path"]
