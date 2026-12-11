#!/usr/bin/env python3
"""Render snapshots of the brain space (design v21 §2.9 (3)), developer-run.

One harness mod per view, shown a golden document instead of loading anything:
`herdr-app check --print-spec` prints the element tree it renders, compared with
`snapshots/<view>.txt` after the colour values (theme-dependent) are replaced.
The harness mods never run a program; `HERDR_APP_HOME` points at a scratch
folder, so nothing is written to the real app folder and no window is touched.

    run.py --view today            # exit 0 when the snapshot matches
    run.py --view today --update   # rewrite its snapshot
    run.py --all [--update]
    run.py --list

`herdr-app` is found on PATH, or named by HERDR_APP.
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


def view_cases() -> dict:
    ui, ui_min = golden("ui"), golden("ui-minimal")
    page, page_min = golden("page"), golden("page-minimal")
    pages = golden("pages")
    people = copy.deepcopy(pages)
    people["pages"] = [p for p in people["pages"] if "person" in p["tags"]]
    people["filter"] = {"kind": None, "tag": "person", "under": None}
    inbox = golden("inbox")
    inbox["entries"][-1]["committed"] = True
    cases = {
        "today": ("view", view_fixture(ui, "today", golden("day"), {"page": page})),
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
            "paths": ["/s", "/s/projects/a.md", "/s/raw/inbox.md", "/s/modules/x.toml", "/s/.git/HEAD",
                      "/s/.git/refs/heads/main", "/s/.git/logs/HEAD", "/s/.git/packed-refs", "/s/.git/index",
                      "/s/.git/brain/activity-v2.json", "/s/.git/objects/ab/cd", "/s/tmp", "/s/tmp/scratch.md"]}),
    }
    for name in ("home-maintenance", "decisions", "reading-list", "project-board"):
        doc = golden(f"module-{name}")
        key = {"calendar": "calendar", "table": "table", "list": "list", "board": "board"}[doc["view"]]
        cases[f"module-{key}"] = ("view", view_fixture(ui, f"module:{name}", doc, {"page": page}))
    return cases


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


def run_view(name: str, update: bool, cases: dict) -> bool:
    got = render(name, cases)
    path = SNAPS / f"{name}.txt"
    if update:
        SNAPS.mkdir(exist_ok=True)
        path.write_text(got, encoding="utf-8")
        return True
    if not path.exists():
        print(f"SNAP MISSING {name} (--update writes it)", file=sys.stderr)
        return False
    want = path.read_text(encoding="utf-8")
    if want == got:
        return True
    sys.stderr.writelines(difflib.unified_diff(want.splitlines(True), got.splitlines(True),
                                               f"snapshots/{name}.txt", "rendered"))
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--view")
    which.add_argument("--all", action="store_true")
    which.add_argument("--list", action="store_true")
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args(argv)
    cases = view_cases()
    if a.list:
        print("\n".join(cases))
        return 0
    if a.view and a.view not in cases:
        raise SystemExit(f"run.py: no view {a.view!r} (have: {', '.join(cases)})")
    names = list(cases) if a.all else [a.view]
    failed = [n for n in names if not run_view(n, a.update, cases)]
    for n in failed:
        print(f"SNAP FAIL {n}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
