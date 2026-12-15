"""Shared fixtures for the workload tests (`day`, `health`, the dstask reader,
horizon and milestones): a store directory without git, a fake dstask the CLI
reaches through BRAIN_DSTASK, page and task builders, and an in-process runner
that can replace the activity clock. Not a test module (the name does not match
the discovery pattern).

It is also the acceptance blocks' fixture-content command (v21):

    python3 tests/workload.py seed STORE [--profile full|minimal]

writes the `full` or `minimal` profile's pages (PROFILES) into STORE and
commits each group with `brain commit` (a generated message), so a later write
meets a clean tree. Commits carry fixed dates (the test clock's day, else DAY),
so the content and the history are deterministic. The fast tests build the
same two stores in process with `WorkloadCase.seed(profile)` (no git)."""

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
from fixture import (TEMPLATE_IGNORE, TEMPLATES, SandboxCase, check_contract_output, load_brain,
                     quiet, tclock, tree_bytes)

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
    lines = [f'{k}: "{v}"' if isinstance(v, str) and v.startswith("[[") else f"{k}: {v}"
             for k, v in f.items()]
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
    """A fast-tier store (the templates, no git) with a fake dstask wired in.
    The CLI's in-process calls run the fake in this process too
    (`fake_dstask.run_inproc`), unless `inproc_dstask` is False (the tests of
    the dstask boundary itself) or a test calls `real_dstask()`."""

    day = DAY
    inproc_dstask = True

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, self.store, ignore=TEMPLATE_IGNORE)
        self.tasks_file = self.sb.root / "tasks.json"
        self.resolved_file = self.sb.root / "resolved.json"
        self.resolved_file.write_text("[]", encoding="utf-8")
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
                                                   tasks=self.tasks_file,
                                                   resolved=self.resolved_file)
        self.env["BRAIN_DSTASK"] = str(self.shims[mode])
        if self.inproc_dstask:
            self.sb.inproc[str(self.shims[mode])] = fake_dstask.run_inproc

    def real_dstask(self):
        """Every dstask call of this test through the real shim process."""
        self.inproc_dstask = False
        self.sb.inproc.clear()

    def tasks(self, items):
        self.tasks_file.write_text(json.dumps(items), encoding="utf-8")

    def resolved(self, items):
        self.resolved_file.write_text(json.dumps(items), encoding="utf-8")

    def series(self, sid="n-0000a1", title="1:1 with Pat", with_=("pat-doe",), cadence="1w",
               created="2026-12-01", status="active", extra="", **fields):
        """A series page (and its people, when they have none yet)."""
        for who in with_:
            if not (self.store / f"resources/{who}.md").exists():
                self.person(who)
        links = "with:\n" + "".join(f'  - "[[{w}]]"\n' for w in with_)
        if cadence:
            links += f"cadence: {cadence}\n"
        self.put(f"resources/{sid}.md", fm(title, "resource", status, created=created,
                                           extra=links + extra, tags=["series"], **fields))
        return f"resources/{sid}.md"

    def meeting(self, sid, date, status="done", topics=(), title="1:1 with Pat", decisions=()):
        """A meeting page of series `sid` at its neutral path."""
        body = "\n## Topics\n" + "".join(f"- [ ] {t}\n" for t in topics)
        body += "\n## Notes\n\n## Decisions\n" + "".join(f"- {d}\n" for d in decisions)
        rel = f"resources/{sid}/{date}-{sid}.md"
        self.put(rel, fm(f"{title} — {date}", "resource", status, created=date,
                         extra=f'parent: "[[{sid}]]"\n', tags=["event"]) + body)
        return rel

    def config(self, text):
        (self.store / "brain.toml").write_text(text, encoding="utf-8")

    def seed(self, profile="full"):
        """The seed profile's pages in this (git-less) store."""
        return write_profile(self.store, profile)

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
        check_contract_output(args, out.getvalue())
        return code, out.getvalue(), quiet(err.getvalue())

    def module(self):
        with mock.patch.dict(os.environ, {**self.sb.env, **self.env}, clear=True):
            return load_brain()


class SeriesCase(WorkloadCase):
    def call(self, name, *args, day=None, seed=None, **kw):
        """A brain.py function, called in this process under the test environment."""
        env = {**self.sb.env, **self.env}
        if day:
            env["BRAIN_TODAY"] = day
        if seed:
            env["BRAIN_TEST_SEED"] = seed
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            return getattr(b, name)(*args, **kw)

    def state(self, rel, day=None):
        """The `_series_state` of the series page at `rel`, as a dict."""
        env = {**self.sb.env, **self.env}
        if day:
            env["BRAIN_TODAY"] = day
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            pages = [p for p in b._pages_at("worktree") if p.has_fm]
            page = next(p for p in pages if b.rel(p.path) == rel)
            return b._series_state(page, pages, b._load_config())

    def check(self, *args, day=None):
        r = self.b("check", *args, extra={"BRAIN_TODAY": day} if day else None)
        return r.returncode, r.stderr

    def refused(self, *args, says, extra=None):
        """Run the CLI, assert it refused (exit 1) with `says` in its stderr and
        left every file of the store as it was; the result."""
        before = tree_bytes(self.store)
        r = self.b(*args, extra=extra)
        self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
        for needle in ([says] if isinstance(says, str) else says):
            self.assertIn(needle, r.stderr, args)
        self.assertEqual(tree_bytes(self.store), before, f"{args}: a refusal changed the store")
        return r


# -- the seed profiles ----------------------------------------------------------
# Invented, varied content every later package's tests and acceptance blocks
# build on: `full` has a work chain with milestones and a due date, two people,
# a 1:1 series with one held meeting, your own review and evidence pages, pages
# for the four example store modules (a book, a maintenance job with a date, a
# decision, a second project) and two inbox captures (one file each); `minimal` only the area, the
# goal and project-x (no person, series, review or evidence).

SEED_SERIES = "n-0000a1"


def _inbox_files() -> dict:
    """The seed's two inbox captures (v22: one file each), named and hashed by
    the CLI's own renderer: one about nothing, one about project-x."""
    import datetime  # noqa: PLC0415
    render = load_brain()._inbox_render
    out = {}
    for stamp, text, link in (("2026-12-01 09:30", "look into the backup schedule", None),
                              ("2026-12-01 10:15", "ask when the first review is", "[[project-x]]")):
        cap = render(datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M"), text, link)
        out[cap["path"]] = cap["content"]
    return out


def _work_chain() -> dict:
    return {
        "areas/example-area.md": fm("Example area", "area", "active"),
        "goals/example-goal.md": fm("Example goal", "goal", "active", due="2026-12-31",
                                    parent="[[example-area]]"),
        "projects/project-x.md": (
            fm("Project X", "project", "active", due="2026-12-20", attention="focus",
               next="draft the plan", parent="[[example-goal]]")
            + "\n## Milestones\n\n- [x] 2026-11-20 — kickoff\n"
              "- [ ] 2026-12-15 — first review\n- [ ] 2027-01-10 — launch\n"),
    }


def profile_groups(profile: str = "full") -> list:
    """The commits a profile makes, in order: [{path: text}]. Sensitive pages
    (the series, its meeting) are committed apart from the people they name (N2)."""
    if profile == "minimal":
        return [_work_chain()]
    if profile != "full":
        raise ValueError(f"unknown seed profile {profile!r} (full or minimal)")
    sid = SEED_SERIES
    first = {
        **_work_chain(),
        "projects/project-y.md": fm("Project Y", "project", "planned"),
        "resources/pat-doe.md": fm("Pat Doe", "resource", "active", tags=["person"]),
        "resources/sam-roe.md": fm("Sam Roe", "resource", "active", tags=["person"]),
        "resources/example-book.md": fm("An example book", "resource", "active", tags=["book"]),
        "resources/clear-gutters.md": fm("Clear the gutters", "resource", "active",
                                         due="2026-12-14", tags=["maintenance"]),
        "resources/plain-text-notes.md": fm("Keep notes in plain text", "resource", "active",
                                            tags=["decision"]),
        **_inbox_files(),
    }
    second = {
        f"resources/{sid}.md": fm("1:1 with Pat", "resource", "active", created="2026-12-01",
                                  extra='with:\n  - "[[pat-doe]]"\ncadence: 1w\n',
                                  tags=["series"]),
        f"resources/{sid}/2026-12-02-{sid}.md": (
            fm("1:1 with Pat — 2026-12-02", "resource", "done", created="2026-12-02",
               extra=f'parent: "[[{sid}]]"\n', tags=["event"])
            + "\n## Topics\n- [ ] agree the review date\n- [x] covered\n"),
        "resources/evidence-self.md": (
            fm("Evidence", "resource", "active", created="2026-12-01", tags=["evidence"])
            + "\n## Evidence\n\n- 2026-11-20 — shipped the kickoff notes\n"
              "- 2026-11-10 — reviewed the plan\n"),
        "resources/review-example.md": (
            fm("Review", "resource", "planned", created="2026-12-01", due="2027-01-08",
               tags=["perf-review"]) + "\n## Evidence\n\n## Outcome\n"),
    }
    return [first, second]


def write_profile(store: Path, profile: str = "full") -> list:
    """Every file of the profile, written into `store` (no commit): its paths."""
    paths = []
    for group in profile_groups(profile):
        for relp, text in group.items():
            p = Path(store) / relp
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            paths.append(relp)
    return paths


def _brain_inproc(*argv) -> int:
    """`brain ARGV` in this process (a fresh module), as a shell would run it."""
    b = load_brain()
    with mock.patch.object(sys, "argv", ["brain", *map(str, argv)]):
        try:
            return b.main() or 0
        except SystemExit as e:
            if isinstance(e.code, str):
                print(e.code, file=sys.stderr)
                return 1
            return e.code or 0


def seed(store: Path, profile: str = "full") -> int:
    """Write the profile into `store` and commit each group with `brain commit`
    (no -m: the message is generated). Exit code of the first failure, else 0."""
    store = Path(store).resolve()
    day = os.environ.get("BRAIN_TODAY") or DAY
    stamp = f"{day}T09:00:00+01:00"
    dates = {k: os.environ.get(k) or stamp for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")}
    with mock.patch.dict(os.environ, dates):
        for group in profile_groups(profile):
            for relp, text in group.items():
                p = store / relp
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                code = _brain_inproc("--store", store, "commit", *group)
            if code:
                print(f"seed: brain commit failed ({code})", file=sys.stderr)
                return code
    return 0


def main(argv: list) -> int:
    import argparse  # noqa: PLC0415
    p = argparse.ArgumentParser(prog="workload.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed", help="write a fixture profile into a store and commit it")
    s.add_argument("store")
    s.add_argument("--profile", choices=("full", "minimal"), default="full")
    args = p.parse_args(argv)
    return seed(Path(args.store), args.profile)


__all__ = ["DAY", "NO_DATE", "V", "WorkloadCase", "SeriesCase", "fm", "task", "Path",
           "profile_groups", "write_profile", "seed", "SEED_SERIES"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
