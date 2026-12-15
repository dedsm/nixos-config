#!/usr/bin/env python3
"""Render snapshots of the brain space (design v21 §2.9 (3)), developer-run.

One harness mod per view, shown a golden document instead of loading anything:
`herdr-app check --print-spec` prints the element tree it renders, compared with
`snapshots/<view>.txt` after the colour values (theme-dependent) are replaced.
The harness mods never run a program; `HERDR_APP_HOME` points at a scratch
folder, so nothing is written to the real app folder and no window is touched.

    run.py --view today            # exit 0 when the snapshot matches
    run.py --view today --update   # rewrite its snapshot
    run.py --all [--update]        # every case, rendered in parallel (-j N, default: CPUs)
    run.py --list

`herdr-app` is found on PATH, or named by HERDR_APP. Each render runs in its own
temporary folder, made under TMPDIR (Python's tempfile rules).
"""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOD = HERE.parent.parent
SKILL = MOD.parent
GOLDEN = SKILL / "tests" / "golden"
SNAPS = HERE / "snapshots"
sys.path.insert(0, str(MOD / "tools"))
import assemble  # noqa: E402


def golden(name: str) -> dict:
    text = (GOLDEN / f"{name}.json").read_text(encoding="utf-8")
    return json.loads(text.replace("<generated_at>", "2026-12-09T09:00:00+01:00"))


def view_fixture(ui, view, doc=None, docs=None, **extra) -> dict:
    return {"ui": ui, "view": view, "doc": doc, "docs": docs, **extra}


def drop_views(ui: dict, *ids: str) -> dict:
    ui = copy.deepcopy(ui)
    ui["views"] = [v for v in ui["views"] if v["id"] not in ids]
    return ui


def locked(ui: dict) -> dict:
    ui = copy.deepcopy(ui)
    ui["store"].update(state="locked", version=None,
                       remedy="brain encrypt --unlock (needs your GPG key)")
    ui["views_state"] = "partial"
    ui["views"] = [v for v in ui["views"] if v["reason"] == "always"]
    ui["hidden"] = [{"id": i, "reason": "store locked"} for i in
                    ("meetings", "reviews", "people")]
    return ui


def with_meetings(minimal: dict, full: dict) -> dict:
    """The minimal store's ui after its first series: Meetings is added in its default place."""
    ui = copy.deepcopy(minimal)
    meet = next(v for v in full["views"] if v["id"] == "meetings")
    ui["views"].insert(1, meet)
    ui["hidden"] = [h for h in ui["hidden"] if h["id"] != "meetings"]
    return ui


def flow_ui(ui: dict) -> dict:
    """The slice of brain.ui a popup or dialog is given (the mod's flowUi)."""
    return {"store": {"path": ui["store"]["path"]}, "session": ui["session"], "handoffs": ui["handoffs"]}


def flow_fixture(ui, spec, **extra) -> dict:
    ctx = {"ui": flow_ui(ui), "stem": None, "peopleCommand": None, **extra.pop("ctx", {})}
    return {"flow": {**spec, "ctx": ctx, **extra}}


def action(page: dict, key: str) -> dict:
    return next(a for a in page["actions"] if a["key"] == key)


def refusal(code: str, message: str, remedy) -> dict:
    return {"code": code, "message": message, "remedy": remedy}


def terminal(address, value, agent=True, status="idle", tab="tb1", in_space=True) -> dict:
    return {"address": address, "value": value, "agent": agent, "status": status, "tab": tab, "inSpace": in_space}


def session_cases() -> list:
    s = "/s"
    return [
        {"name": "none", "store": s, "terms": []},
        {"name": "idle agent", "store": s, "terms": [terminal("t1", s)]},
        {"name": "working agent", "store": s, "terms": [terminal("t1", s, status="working")]},
        {"name": "finished a turn, not yet looked at", "store": s, "terms": [terminal("t1", s, status="done")]},
        {"name": "agent waits for the person", "store": s, "terms": [terminal("t1", s, status="blocked")]},
        {"name": "status unknown", "store": s, "terms": [terminal("t1", s, status="silent")]},
        {"name": "agent exited", "store": s, "terms": [terminal("t1", s, agent=False, status="silent")]},
        {"name": "newest wins", "store": s, "terms": [terminal("t1", s), terminal("t2", s, status="working")]},
        {"name": "another store's session in this space", "store": s, "terms": [terminal("t1", "/other")]},
        {"name": "another store's session elsewhere", "store": s, "terms": [terminal("t1", "/other", in_space=False)]},
    ]


def space_cases() -> list:
    def space(id, name, named, *tabs):
        return {"id": id, "name": name, "named": named, "tabs": [{"id": t} for t in tabs]}

    def pane(tab, terminal=None, mod=None):
        return {"tab": tab, "terminal": terminal, "mod": mod}

    work = space("sp-work", "nixos-config", False, "tb1")
    brain = space("sp-brain", "brain", True, "tb2")
    views = space("sp-views", "notes", True, "tb3")
    folder = space("sp-folder", "brain", False, "tb4")
    session_in_work = [pane("tb1", "t1")]
    case = lambda name, known, spaces, panes, labelled=(): {  # noqa: E731
        "name": name, "known": known, "spaces": spaces, "panes": panes, "labelled": list(labelled)}
    return [
        case("no space at all", None, [], []),
        case("only a session terminal in a work space", None, [work], session_in_work, ["t1"]),
        case("a remembered id with nothing of the brain's", "sp-work", [work], session_in_work, ["t1"]),
        case("a space nobody named, in a folder called brain", None, [folder], [pane("tb4", "t4")], ["t4"]),
        case("named brain", None, [work, brain], session_in_work, ["t1"]),
        case("holds a brain view", None, [work, views], [pane("tb3", mod="brain")]),
        case("remembered wins", "sp-views", [brain, views], [pane("tb3", mod="brain")]),
        case("the session's space before the first", None, [brain, views],
             [pane("tb3", "t3", "brain"), pane("tb3", "t3")], ["t3"]),
    ]


def lines_tables(ui: dict) -> list:
    """Every decision table, for the one `lines` case that prints them all, each headed by its name."""
    return list(lines_cases(ui).values())


def lines_cases(ui: dict) -> dict:
    page = golden("page")
    day = golden("day")
    ui_min = golden("ui-minimal")
    chip_about = {"id": "about", "stem": "project-x"}
    picks = {i["item"].get("stem") or "task": i["item"] for i in day["pick"]}
    o1_row = {"stem": "o1", "actions": picks["o1"]["actions"]}
    o1_page = {**page, "page": {**page["page"], "stem": "o1"}, "actions": [], "handoffs": []}
    task_row = {"stem": None, "actions": picks["task"]["actions"]}
    return {
        "session": {"kind": "session", "cases": session_cases()},
        "space": {"kind": "space", "cases": space_cases()},
        "strip": {"kind": "strip", "cases": [
            {"name": "never opened", "focus": {"pane": "p1", "terminal": "t1"}, "strip": None},
            {"name": "up, with the keyboard", "focus": {"pane": None, "terminal": "t9"}, "strip": {"overlay": "o4", "terminal": "t9"}},
            {"name": "closed by a click beside it (the focus is back on a pane)", "focus": {"pane": "p1", "terminal": "t1"},
             "strip": {"overlay": "o4", "terminal": "t9"}},
            {"name": "another overlay's terminal has the keyboard", "focus": {"pane": None, "terminal": "t3"},
             "strip": {"overlay": "o4", "terminal": "t9"}},
            {"name": "the session tab itself in front", "focus": {"pane": "p7", "terminal": "t9"}, "strip": {"overlay": "o4", "terminal": "t9"}},
            {"name": "herdr reports no focus", "focus": None, "strip": {"overlay": "o4", "terminal": "t9"}},
        ]},
        "close": {"kind": "close", "cases": [
            {"name": "not started yet", "seen": False, "term": {"shell": True}},
            {"name": "editor running", "seen": False, "term": {"shell": False}},
            {"name": "editor running again", "seen": True, "term": {"shell": False}},
            {"name": "back at the shell after the editor", "seen": True, "term": {"shell": True}},
            {"name": "terminal gone after the editor", "seen": True, "term": None},
            {"name": "terminal gone, never seen", "seen": False, "term": None},
            {"name": "a shell never seen running, listed 3 s ago", "seen": False, "term": {"shell": True}, "age": 3000},
            {"name": "a shell never seen running, listed 20 s ago (the program ended before the first look)",
             "seen": False, "term": {"shell": True}, "age": 20000},
            {"name": "the program still running, listed 20 s ago", "seen": False, "term": {"shell": False}, "age": 20000},
        ]},
        "target": {"kind": "target", "cases": [
            {"name": "a row, the detail not opened yet", "row": o1_row, "shown": None},
            {"name": "a row, the detail shows its own page", "row": o1_row, "shown": {"stem": "o1", "page": True, "doc": o1_page}},
            {"name": "a row, the detail shows a followed link", "row": o1_row, "shown": {"stem": "project-x", "page": True, "doc": page}},
            {"name": "a row, the followed page still loading", "row": o1_row, "shown": {"stem": "project-x", "page": True, "doc": None}},
            {"name": "no row, the detail shows a page", "row": None, "shown": {"stem": "project-x", "page": True, "doc": page}},
            {"name": "a review row, the detail is the next review (not a page)", "row": o1_row,
             "shown": {"stem": "review-example", "page": False, "doc": None}},
            {"name": "a row of no page (a task), the detail local", "row": task_row, "shown": {"stem": None, "page": False, "doc": None}},
            {"name": "nothing selected", "row": None, "shown": None},
        ]},
        "toast": {"kind": "toast", "cases": [
            {"name": "about a sensitive page", "about": "n-0000a1", "message": "projects: 1 file"},
            {"name": "inbox only", "about": None, "message": ""},
        ]},
        "handoff": {"kind": "handoff", "cases": [
            {"name": "process", "ui": ui, "key": "process_inbox", "params": {}},
            {"name": "file an entry", "ui": ui, "key": "file_entry", "params": {"path": "raw/inbox/2026-12-09-0900-e-08a7764d.md"}},
            {"name": "a page", "ui": ui, "key": "update_page", "params": {"path": "projects/project-x.md", "stem": "project-x"}},
            {"name": "the session's first message", "ui": ui, "key": "open", "params": {}},
            {"name": "a placeholder with nothing to fill it", "ui": ui, "key": "file_entry", "params": {}},
            {"name": "a template this store lacks", "ui": ui_min, "key": "summarise_meeting", "params": {"path": "x"}},
        ]},
        "argv": {"kind": "argv", "cases": [
            {"name": "set", "argv": action(page, "next")["argv"], "value": "draft the plan"},
            {"name": "no value", "argv": action(page, "done")["argv"], "value": ""},
            {"name": "a value that looks like an option", "argv": action(page, "next")["argv"], "value": "--force"},
        ]},
        "capture": {"kind": "capture", "cases": [
            {"name": "about a page item", "chip": {"id": "about", "stem": "project-x", "item": "projects/project-x.md"}, "text": "webhook needs a retry budget", "from": "today"},
            {"name": "about a task of no page", "chip": {"id": "about", "stem": None, "item": "dstask:5f0c2d54-1111-4222-8333-944455566677"}, "text": "ask for the quote", "from": "today"},
            {"name": "inbox", "chip": {"id": "box"}, "text": "call the plumber"},
            {"name": "module", "chip": {"id": "module", "module": "home-maintenance"}, "text": "gutters cleared", "from": "module:home-maintenance"},
            {"name": "a text that looks like an option", "chip": {"id": "box"}, "text": "--drop e-00000000"},
        ]},
        "where": {"kind": "where", "cases": [
            {"name": "about", "where": ui["capture"]["where"], "chip": {"id": "about", "title": "Project X"}},
            {"name": "module", "where": ui["capture"]["where"], "chip": {"id": "module", "module": "home-maintenance"}},
            {"name": "inbox", "where": ui["capture"]["where"], "chip": {"id": "box"}},
        ]},
        "preview": {"kind": "preview", "cases": [
            {"name": "module", "template": "{text} (re: [[example-area]])", "text": "gutters cleared"},
            {"name": "a pasted note of two lines", "template": "{text}", "text": "first line\nsecond   line"},
        ]},
        "chips": {"kind": "chips", "cases": [
            {"name": "focused item", "args": {"aboutStem": "project-x", "aboutItem": "projects/project-x.md", "aboutTitle": "Project X"}},
            {"name": "a task of no page", "args": {"aboutStem": None, "aboutItem": "dstask:5f0c2d54", "aboutTitle": "Ask for the quote"}},
            {"name": "from anywhere", "args": {"aboutStem": None}},
            {"name": "module tab", "args": {"aboutStem": None, "module": "home-maintenance", "moduleTemplate": "{text}"}},
            {"name": "module tab, item focused", "args": {"aboutStem": "project-x", "aboutItem": "projects/project-x.md", "aboutTitle": "Project X", "module": "reading-list", "moduleTemplate": "{text}"}},
        ]},
    }


def view_cases() -> dict:
    ui, ui_min = golden("ui"), golden("ui-minimal")
    page, page_min = golden("page"), golden("page-minimal")
    pages = golden("pages")
    people = copy.deepcopy(pages)
    people["pages"] = [p for p in people["pages"] if "person" in p["tags"]]
    people["filter"] = {"kind": None, "tag": "person", "under": None}
    inbox = golden("inbox")
    inbox["entries"][-1]["committed"] = True
    # a task selected (the Pick's first task, alone), with the context brain gives it
    day_task = copy.deepcopy(golden("day"))
    first_task = next(e for e in day_task["pick"] if e["item"]["type"] == "task")
    first_task["item"]["context"] = {
        "project": {"path": "projects/project-x.md", "stem": "project-x", "title": "Project X",
                    "sensitive": False},
        "sources": [{"page": {"path": "resources/n-0000a1/2026-12-02-n-0000a1.md",
                              "stem": "2026-12-02-n-0000a1", "title": "1:1 with Pat — 2026-12-02",
                              "sensitive": True},
                     "date": "2026-12-02", "line": "Pat asked for the options audit by Friday"},
                    {"page": {"path": "projects/project-x.md", "stem": "project-x",
                              "title": "Project X", "sensitive": False},
                     "date": None, "line": None}],
        "created": "2026-12-02"}
    day_task["pick"] = [first_task]
    cases = {
        "today": ("view", view_fixture(ui, "today", golden("day"), {"page": page})),
        "today-task": ("view", view_fixture(ui, "today", day_task, at=1)),
        "today-minimal": ("view", view_fixture(ui_min, "today", golden("day-minimal"), {"page": page_min})),
        "meetings": ("view", view_fixture(ui, "meetings", golden("series"),
                                          {"prep": golden("prep"), "list": golden("meetings")})),
        "reviews": ("view", view_fixture(ui, "reviews", golden("reviews"),
                                         {"perf": golden("perf"), "evidence": golden("evidence")})),
        "people": ("view", view_fixture(ui, "people", people, {"page": page})),
        "inbox": ("view", view_fixture(ui, "inbox", inbox)),
        "browse": ("view", view_fixture(ui, "browse", pages, {"page": page}, at=2)),
        "locked": ("view", view_fixture(locked(ui), "today")),
        "skew": ("view", view_fixture(skewed(ui), "today", golden("day"))),
        "skew-banner": ("view", view_fixture(skewed(ui), "inbox", inbox)),
        "gone": ("view", view_fixture(gone(ui), "reviews", title="Reviews")),
        "unknown-kind": ("view", view_fixture(unknown_kind(ui), "today", golden("day"))),
        "plain": ("view", view_fixture(plain(ui), "today", golden("day-plain"), {"page": page})),
        "help": ("view", view_fixture(ui, "today", golden("day"), {"page": page}, help=True)),
        "tabplan-full": ("plan", {"ui": ui, "tabs": {}, "live": []}),
        "tabplan-minimal": ("plan", {"ui": ui_min, "tabs": {}, "live": []}),
        "tabplan-added": ("plan", {"ui": with_meetings(ui_min, ui),
                                   "tabs": {"today": "t1", "inbox": "t2", "browse": "t3"},
                                   "live": ["t0", "t1", "t2", "t3"]}),
        "tabplan-gone": ("plan", {"ui": gone(ui), "tabs": {v["id"]: f"t{n}" for n, v in enumerate(ui["views"], 1)},
                                  "live": [f"t{n}" for n in range(0, len(ui["views"]) + 1)]}),
        "tabplan-partial": ("plan", {"ui": locked(ui), "tabs": {v["id"]: f"t{n}" for n, v in enumerate(ui["views"], 1)},
                                     "live": [f"t{n}" for n in range(0, len(ui["views"]) + 1)]}),
        "tabplan-skew": ("plan", {"ui": ui_major(ui), "tabs": {}, "live": []}),
        "watch": ("watch", {
            "root": "/s", "watch": ui["watch"],
            "paths": ["/s", "/s/projects/a.md", "/s/raw/inbox/2026-12-09-0900-e-08a7764d.md", "/s/modules/x.toml", "/s/.git/HEAD",
                      "/s/.git/refs/heads/main", "/s/.git/logs/HEAD", "/s/.git/packed-refs", "/s/.git/index",
                      "/s/.git/brain/activity-v2.json", "/s/.git/objects/ab/cd", "/s/tmp", "/s/tmp/scratch.md"]}),
    }
    series = golden("series")
    day = golden("day")
    task = next(i for items in day["sections"].values() for i in items if i["type"] == "task")
    pick = day["pick"][0]["item"]
    status, due, nxt, done = (action(page, k) for k in ("status", "due", "next", "done"))
    confirm = {**done, "confirm": "This page has open children. Mark it done anyway?"}
    pages_input = {**nxt, "label": "Set parent", "input": {"name": "value", "type": "page", "choices": None, "default": None, "kinds": None}}
    pages_list = [{"text": f"{p['title']} {p['stem']}", "page": p} for p in pages["pages"]]
    flow = lambda spec, **kw: ("view", flow_fixture(ui, spec, **kw))   # noqa: E731
    run_spec = lambda a, **seed: {"type": "run", "action": a, "seed": seed}  # noqa: E731
    cases.update({
        "actions-page": flow({"type": "menu", "items": pick["actions"] + [
            {"key": "handoff-update_page", "label": ui_page_handoff(page), "mnemonic": None, "argv": None, "input": None,
             "confirm": None, "handoff": {"key": "update_page", "params": {"path": "projects/o1.md", "stem": "o1"}}}]},
            ctx={"stem": "o1"}),
        "actions-meeting": flow({"type": "menu", "items": series["series"][0]["actions"]}, ctx={"stem": "n-0000a1"}),
        "actions-task": flow({"type": "menu", "items": task["actions"]}),
        "input-text": flow(run_spec(nxt, phase="input", value="draft the plan")),
        "input-date": flow(run_spec(due, phase="input", value="2026-12-20")),
        "input-enum": flow(run_spec(status, phase="input", choiceAt=3)),
        "input-page": flow(run_spec(pages_input, phase="input", pages=pages_list, value="")),
        "confirm": flow(run_spec(confirm, phase="confirm")),
        "running": flow(run_spec(done, phase="running")),
        # The refusal dialog's branches (flow.js drawRefusal): Show page when a stem is known (dirty,
        # from brain's own refusal document), Unlock for `locked` (no stem); every code has a remedy.
        # Other codes differ only in brain's text. The error state is a separate drawing.
        "refusal-dirty": flow(run_spec(done, phase="refused", result=golden("write-refusal")["refusal"]), ctx={"stem": "project-x"}),
        "refusal-locked": flow(run_spec(done, phase="refused", result=refusal(
            "locked", "the store is locked (git-crypt)", "brain encrypt --unlock (needs your GPG key)"))),
        "refusal-error": flow(run_spec(done, phase="error", error="brain did not answer in time. Nothing was repeated: look at the page before trying again.")),
        "capture-about": ("capture", capture_fixture(ui, about="project-x", title="Project X", text="webhook needs a retry budget")),
        "capture-inbox": ("capture", capture_fixture(ui, text="call the plumber about the boiler")),
        "capture-module": ("capture", capture_fixture(ui, module="home-maintenance", template="{text} (re: [[example-area]])",
                                                      text="gutters cleared, check again in spring")),
        "capture-long": ("capture", capture_fixture(ui, text="first line\nsecond line", about="project-x", item="projects/project-x.md", title="Project X")),
        "capture-task": ("capture", capture_fixture(ui, text="ask for the quote", item="dstask:5f0c2d54-1111-4222-8333-944455566677", title="Ask for the quote")),
        "capture-refused": ("capture", capture_fixture(ui, text="call the plumber", refusal=refusal(
            "locked", "store is locked (git-crypt)", "brain encrypt --unlock (needs your GPG key)"))),
        "undo-two": ("undo", {"entries": inbox["entries"]}),
        "undo-none": ("undo", {"entries": []}),
        "inbox-actions": ("view", view_fixture(ui, "inbox", inbox_with_actions(), at=1)),
        "lines": ("lines", {"tables": lines_tables(ui)}),
    })
    for name in ("home-maintenance", "decisions", "reading-list", "project-board"):
        doc = golden(f"module-{name}")
        key = {"calendar": "calendar", "table": "table", "list": "list", "board": "board"}[doc["view"]]
        cases[f"module-{key}"] = ("view", view_fixture(ui, f"module:{name}", doc, {"page": page}))
    return cases


def capture_fixture(ui, **kw) -> dict:
    return {"ui": ui, **kw}


def ui_page_handoff(page: dict) -> str:
    return next(h["label"] for h in page["handoffs"] if h["key"] == "update_page")


def inbox_with_actions() -> dict:
    """The inbox as brain gives it for a writable store whose lines are all committed: File this and
    Drop come from brain's own `inbox` (golden/inbox-committed.json, written by test_fast_contracts)."""
    return golden("inbox-committed")


def skewed(ui):
    ui = copy.deepcopy(ui)
    ui["contracts"]["brain.day"] = 2
    return ui


def ui_major(ui):
    """A brain.ui of a major this mod does not know: the tab plan must be empty."""
    ui = copy.deepcopy(ui)
    ui["schema"] = "brain.ui/2"
    return ui


def gone(ui):
    ui = drop_views(ui, "reviews")
    ui["hidden"] = [{"id": "reviews", "reason": "no review cycle, review or evidence page"}]
    return ui


def unknown_kind(ui):
    ui = copy.deepcopy(ui)
    ui["views"][0]["kind"] = "timeline"
    return ui


def plain(ui):
    ui = copy.deepcopy(ui)
    ui["store"].update(state="plain", remedy="this store is not encrypted, and v20+ stores are: brain encrypt")
    return ui


# ---- running ---------------------------------------------------------------------------------
COLOUR = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")
NOISE = ("Keyboard Layouts:",)


def herdr_app() -> str:
    found = os.environ.get("HERDR_APP") or shutil.which("herdr-app")
    if not found:
        raise SystemExit("run.py: herdr-app not found (PATH, or HERDR_APP)")
    return found


def normalise(text: str) -> str:
    lines = [ln for ln in text.splitlines() if not ln.startswith(NOISE)]
    return COLOUR.sub("<color>", "\n".join(lines)).rstrip() + "\n"


def render(name: str, cases: dict) -> str:
    kind, fixture = cases[name]
    with tempfile.TemporaryDirectory(prefix="brain-ui-") as tmp:
        tmp = Path(tmp)
        out = tmp / "mod"
        assemble.assemble(f"harness-{kind}", ["/nix/store/harness/bin/brain"], None, "nvim", out,
                          src=HERE / "harness" / kind)
        (out / "fixture.js").write_text(f"export default {json.dumps(fixture, indent=1)};\n", encoding="utf-8")
        env = {**os.environ, "HERDR_APP_HOME": str(tmp / "apphome")}
        (tmp / "apphome").mkdir()
        r = subprocess.run([herdr_app(), "check", str(out), "--print-spec"], env=env,
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise SystemExit(f"{name}: herdr-app check failed ({r.returncode})\n{r.stdout}\n{r.stderr}")
        return normalise(r.stdout.split("check passed:")[0])


def run_view(name: str, update: bool, cases: dict) -> str | None:
    """Render one case and compare (or write) its snapshot: None when it matches, else what to print.
    Called from several threads at once, so it prints nothing itself."""
    try:
        got = render(name, cases)
    except SystemExit as e:
        return str(e)
    path = SNAPS / f"{name}.txt"
    if update:
        SNAPS.mkdir(exist_ok=True)
        path.write_text(got, encoding="utf-8")
        return None
    if not path.exists():
        return f"SNAP MISSING {name} (--update writes it)\n"
    want = path.read_text(encoding="utf-8")
    if want == got:
        return None
    return "".join(difflib.unified_diff(want.splitlines(True), got.splitlines(True),
                                        f"snapshots/{name}.txt", "rendered"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--view")
    which.add_argument("--all", action="store_true")
    which.add_argument("--list", action="store_true")
    ap.add_argument("--update", action="store_true")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 4,
                    help="renders at once (each is its own herdr-app process)")
    a = ap.parse_args(argv)
    cases = view_cases()
    if a.list:
        print("\n".join(cases))
        return 0
    if a.view and a.view not in cases:
        raise SystemExit(f"run.py: no view {a.view!r} (have: {', '.join(cases)})")
    names = list(cases) if a.all else [a.view]
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        results = list(pool.map(lambda n: run_view(n, a.update, cases), names))
    failed = []
    for n, problem in zip(names, results):
        if problem is not None:
            sys.stderr.write(problem if problem.endswith("\n") else problem + "\n")
            failed.append(n)
    if a.all:
        for orphan in sorted({p.stem for p in SNAPS.glob("*.txt")} - set(cases)):
            print(f"SNAP ORPHAN {orphan}: no case renders snapshots/{orphan}.txt (remove it)", file=sys.stderr)
    for n in failed:
        print(f"SNAP FAIL {n}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
