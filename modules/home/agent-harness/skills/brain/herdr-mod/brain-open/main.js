// Brain: open. A tiny overlay behind the palette entry (and, in the packaging package, a key): finds
// the brain space, or makes it with one tab per view of `brain ui` (the tabs are brain's, not a list
// here), brings it up, adds a tab a view lacks, and closes itself. It never closes a tab by itself:
// tabs whose view the store no longer has are offered for closing, and the person decides.
import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { checking, closeOverlay, props } from "herdr";
import { MAJORS, parseSchema, readBrain, skewText } from "./data.js";
import { getTabs, putSpace, putTabs } from "./state.js";
import { planTabs } from "./plan.js";
import { addMissing, closeTab, findSpace, liveTabIds, makeSpace, selectSpace, selectTab } from "./tabs.js";
import { kit } from "./ui.js";

export default class BrainOpen extends View {
  init(_props, cx) {
    this.phase = "working";
    this.message = "Opening the brain space…";
    this.stale = [];
    this.links = [];
    this.area = "list";
    this.linkAt = 0;
    if (checking()) return;
    cx.spawn(async (cx) => { await this.open(cx); });
  }

  openPage() {}

  done(cx) {
    const id = props()?.overlay;
    if (id) closeOverlay(id);
    cx.notify();
  }

  fail(message, cx) {
    this.phase = "error";
    this.message = message;
    cx.notify();
  }

  async open(cx) {
    const r = await readBrain(["ui", "--json"]);
    if (r.error) { this.fail(r.error, cx); return; }
    const ui = r.doc;
    const s = parseSchema(ui.schema);
    if (!s || s.name !== "brain.ui" || s.major !== MAJORS["brain.ui"]) {
      this.fail(skewText({ name: "brain.ui", cli: s?.major ?? "?", mod: MAJORS["brain.ui"] }), cx);
      return;
    }

    let space = findSpace(ui);
    let shell = null;
    if (space) {
      putSpace(space);
      selectSpace(space);
    } else {
      const made = await makeSpace(ui.session?.folder ?? ui.store?.path ?? "", cx);
      if (!made) { this.fail("the brain space did not appear", cx); return; }
      space = made.space;
      shell = made.shell;
      putSpace(space);
    }

    // Add what is missing, recording each tab as it exists so a copy reconciling meanwhile sees it.
    const added = await addMissing(ui, space, cx);
    const tabs = getTabs();
    const first = ui.views?.[0]?.id;
    // A space the session strip made has no view tab yet: show the first, as for a space made here.
    if ((shell || added.length === ui.views?.length) && first && tabs[first]) selectTab(tabs[first]);
    // A space cannot start with a mod tab, so it began with a shell tab: once a view tab exists the
    // shell tab has done its job (a space of mod tabs only stays listed and usable, V1).
    if (shell && added.length > 0) closeTab(shell);

    const plan = planTabs(ui, tabs, liveTabIds(space));
    this.stale = [];
    for (const id of plan.stale) this.stale.push({ id, tab: tabs[id] });
    if (this.stale.length === 0) { this.done(cx); return; }
    this.phase = "offer";
    this.message = `${this.stale.length} tab${this.stale.length === 1 ? "" : "s"} show views this store no longer has: close them?`;
    cx.notify();
  }

  closeStale(cx) {
    const tabs = getTabs();
    for (const s of this.stale) {
      closeTab(s.tab);
      delete tabs[s.id];
    }
    putTabs(tabs);
    this.done(cx);
  }

  render(_cx) {
    const u = kit(this), t = u.t;
    return v_flex().size_full().bg(t.popover).p(20).gap(12).justify_center()
      .child(div().text_size(15).font_semibold().child("Brain"))
      .child(div().text_size(12.5).text_color(this.phase === "error" ? t.blocked : t.muted).child(this.message))
      .when(this.phase === "offer", (el) => el.child(h_flex().gap(8)
        .child(u.btn("bo-close", "Close them", (_e, cx) => this.closeStale(cx), true))
        .child(u.btn("bo-keep", "Leave them", (_e, cx) => this.done(cx)))))
      .when(this.phase === "error", (el) => el.child(h_flex().gap(8)
        .child(u.btn("bo-ok", "Close", (_e, cx) => this.done(cx)))));
  }
}
