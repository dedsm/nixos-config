// The brain view: one copy per tab of the space (props.view is a view id from brain.ui/1). It loads
// `brain ui --json` and its own view's read, draws the renderer its `kind` selects, and keeps itself
// current. It decides nothing about content: every order, count, date, flag, label and remedy shown
// here came out of brain.py (design v21 §1.1). Keys and mouse: §2.3-2.4. Refresh: §2.5.
import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, ScrollHandle } from "gpui-base";
import { props, checking, nextCommand, watchFolder, window, openOverlay } from "herdr";
import {
  MAJORS, SCRATCH_STORE, guard, parseSchema, readBrain, relevant, skewOf, skewText, storeSkew,
} from "./data.js";
import { getFocus, getTabs, putFocus, putFocusItem, getSpace } from "./state.js";
import { planTabs } from "./plan.js";
import { addMissing, isShown, liveTabIds, selectTab } from "./tabs.js";
import { kit, narrow, words } from "./ui.js";
import { peopleCommand, rendererFor } from "./registry.js";
import { pageSpec } from "./page.js";
import { flowDialog, flowMenu, Flow } from "./flow.js";
import { flowUi, handoffsOf, itemActions, mnemonicHint, targetOf } from "./actions.js";
import { fillHandoff } from "./handoffs.js";
import { closeWatched, handOff, openEdit, openSession, openUnlock } from "./session.js";
import * as notices from "./notices.js";

// A view with no timer of its own still re-reads this often, so a day that turned over shows (the
// next document's `date` differs from the last one's, design §2.5).
const DATE_CHECK_S = 300;
const WATCH_FALLBACK_MS = 60000;
const DEBOUNCE_MS = 400;

const KEY_HELP = [
  ["j k ↓ ↑", "move in the list (in the detail: between its links)"],
  ["enter l", "open the selected row in the detail panel"],
  ["h backspace", "back through the detail's history"],
  ["tab", "move between the list and the detail"],
  ["/", "filter the list (esc leaves the field)"],
  ["r", "refresh now"],
  ["1-9", "jump to the n-th view"],
  ["a", "the selected item's actions (a mnemonic runs one directly)"],
  ["c C", "capture about the selected item (c) or to the inbox (C)"],
  ["e", "edit the selected page in your editor"],
  ["s S", "show the session (s) or hand the selected item to it (S)"],
  ["?", "this list"],
];

// The first problem with a loaded document's schema, as banner text, or null.
function schemaProblem(doc) {
  const s = parseSchema(doc?.schema);
  if (!s || MAJORS[s.name] === undefined) return `brain sent a document this brain space does not know (${doc?.schema ?? "no schema"})`;
  return s.major === MAJORS[s.name] ? null : skewText({ name: s.name, cli: s.major, mod: MAJORS[s.name] });
}

export class BrainView extends View {
  init(_props, cx) {
    const p = props() ?? {};
    this.flow = null;
    this.viewId = p.view ?? null;
    this.ui = null;
    this.entry = null;
    this.reg = null;
    this.title = null;
    this.err = null;
    this.doc = null;
    this.docErr = null;
    this.rowsAll = [];
    this.at = 0;
    this.area = "list";
    this.linkAt = 0;
    this.links = [];
    this.detail = null;
    this.history = [];
    this.seq = 0;
    this.override = null;
    this.note = "";
    this.help = false;
    this.typing = false;
    this.loading = false;
    this.again = false;
    this.loaded = false;
    this.reconciling = false;
    this.watchFallback = false;
    this.lastDate = null;
    this.width = 1200;
    this.handle = cx.focus_handle();
    if (p.flow) {
      // An overlay copy (the actions popup, or the dialog that runs one write): it loads nothing.
      this.flow = new Flow(p.flow, this, cx);
      // a dialog with a text field leaves the keyboard on that field (the flow focused it)
      if (!this.flow.field) this.handle.focus();
      return;
    }
    this.listScroll = ScrollHandle.new();
    this.filter = InputState.new({ value: "", placeholder: "Filter  ( / )" });
    this.filter.on("change", (_e, cx) => { this.at = this.firstSelectable(); cx.notify(); });
    this.filter.on("submit", (_e, cx) => { this.leaveFilter(); this.openAt(cx); });
    this.begin(cx);
  }

  // Starts loading and the refresh loops. The render-snapshot harness overrides it with `seed`, so a
  // snapshot never runs a program; `herdr-app check` runs init() for real, so it starts nothing too.
  begin(cx) {
    if (checking()) { this.loaded = true; return; }
    cx.spawn(async (cx) => { await this.reload(cx); });
    // scan-allow-begin:command
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        if (c === "focus") { this.typing = false; this.handle.focus(); }
        else if (c === "show") { const stem = getFocus(); if (stem) this.openPage(stem, cx); }
        cx.notify();
      }
    });
    // scan-allow-end:command
    cx.spawn(async (cx) => this.timerLoop(cx));
    cx.spawn(async (cx) => this.watchLoop(cx));
    // the edit and unlock tabs any copy started are closed from here (an overlay cannot outlive them)
    cx.spawn(async (cx) => closeWatched(cx));
  }

  // ---- the refresh loops (§2.5) -----------------------------------------------------------
  async timerLoop(cx) {
    for (;;) {
      await cx.sleep((this.entry?.refresh?.interval_s ?? DATE_CHECK_S) * 1000);
      if (window()?.visible === false) continue;
      await this.reload(cx, true);
    }
  }

  async watchLoop(cx) {
    // No store, nothing to watch: the timer alone keeps this copy current until one appears.
    while (!this.ui?.store?.path || this.ui.store.state === "off") await cx.sleep(1000);
    const root = this.ui.store.path;
    for (;;) {
      let changed;
      try {
        changed = await watchFolder(root);
      } catch (_e) {
        // Linux refuses a tree of over 4096 directories: poll instead, and say so in the footer.
        this.watchFallback = true;
        cx.notify();
        await cx.sleep(WATCH_FALLBACK_MS);
        await this.reload(cx, true);
        continue;
      }
      let any = changed.length === 0;           // a reclaimed watch ends empty: read again
      for (const path of changed) if (relevant(path, root, this.ui?.watch)) any = true;
      if (!any) continue;
      await cx.sleep(DEBOUNCE_MS);
      await this.reload(cx, true);
    }
  }

  // One load in flight: a request that arrives meanwhile is served once, after it.
  async reload(cx, _live = false) {
    if (this.loading) { this.again = true; return; }
    this.loading = true;
    try {
      do {
        this.again = false;
        await this.loadOnce(cx);
      } while (this.again);
    } finally {
      this.loading = false;
    }
  }

  async loadOnce(cx) {
    const u = await readBrain(["ui", "--json"]);
    if (u.error) { this.err = u.error; this.loaded = true; cx.notify(); return; }
    this.err = null;
    this.ui = u.doc;
    this.pickEntry();
    if (!this.entry || !this.reg || this.uiProblem() || this.ui.store?.state === "off") {
      this.loaded = true;
      cx.notify();
      this.reconcile(cx);
      return;
    }
    const d = await readBrain(this.override ?? this.entry.command);
    this.loaded = true;
    if (d.error) { this.docErr = d.error; cx.notify(); return; }
    this.docErr = null;
    const previous = this.doc?.date ?? null;
    this.doc = d.doc;
    const changedDay = previous !== null && previous !== d.doc.date;
    if (this.viewProblem()) { cx.notify(); return; }
    this.rebuildRows(cx, changedDay);
    cx.notify();
    this.reconcile(cx);
  }

  pickEntry() {
    this.entry = null;
    for (const v of this.ui?.views ?? []) if (v.id === this.viewId) this.entry = v;
    if (this.entry) { this.title = this.entry.title; this.reg = rendererFor(this.entry.kind); } else this.reg = null;
  }

  // brain.ui itself at another major: nothing can be shown. Another contract at another major
  // silences only the views that render it.
  uiProblem() {
    const own = schemaProblem(this.ui);
    if (own) return own;
    const skewed = skewOf(this.ui);
    const needs = ["brain.ui", ...(this.reg?.needs ?? [])];
    for (const s of skewed) if (needs.includes(s.name)) return skewText(s);
    return null;
  }
  viewProblem() { return this.doc ? schemaProblem(this.doc) : null; }

  // ---- rows, selection and the detail panel -------------------------------------------------
  shown() { return narrow(this.rowsAll, this.filter.value()); }
  firstSelectable() {
    const rows = this.shown();
    for (let i = 0; i < rows.length; i++) if (!rows[i].static) return i;
    return 0;
  }

  rebuildRows(cx, reopen) {
    const keep = this.shown()[this.at]?.key;
    this.rowsAll = this.reg.rows(this.doc);
    const rows = this.shown();
    let at = -1;
    for (let i = 0; i < rows.length; i++) if (rows[i].key === keep && !rows[i].static) at = i;
    this.at = at >= 0 ? at : this.firstSelectable();
    if (!this.detail || reopen || at < 0) this.openAt(cx);
    else this.refreshDetail(cx);
  }

  selectRow(i, cx) {
    if (i < 0) return;
    this.typing = false;
    this.at = i;
    this.area = "list";
    this.openAt(cx);
    this.handle.focus();
  }

  openAt(cx) {
    const r = this.shown()[this.at];
    if (!r || r.static) { cx.notify(); return; }
    this.history = [];
    this.linkAt = 0;
    this.showSpec(this.reg.open(r), cx);
    this.syncFocus();
  }

  // What the capture dialog opened from a key or the palette is about: the stem, the item id and the
  // view of what `c` would capture on. Only the shown copy publishes it (a tab in the background
  // would overwrite the one in front), and only when it changed. `lastFocus` is a local memo.
  syncFocus() {
    if (checking() || !isShown(this.viewId)) return;
    const c = this.captureTarget();
    const view = this.entry?.id ?? null;
    const memo = JSON.stringify([c.stem, c.item, view]);
    if (memo === this.lastFocus) return;
    this.lastFocus = memo;
    if (c.stem !== getFocus()) putFocus(c.stem);
    putFocusItem({ item: c.item, view });
  }

  openPage(stem, cx) {
    if (this.detail) this.history.push(this.detail);
    this.linkAt = 0;
    this.showSpec(pageSpec(stem), cx);
    this.syncFocus();
  }

  back(cx) {
    const d = this.history.pop();
    if (!d) return;
    this.seq += 1;
    this.detail = d;
    this.linkAt = 0;
    this.syncFocus();
    cx.notify();
  }

  async readSpec(spec) {
    const results = await Promise.all(spec.reads.map((rd) => readBrain(rd.argv)));
    const docs = {};
    let error = null;
    spec.reads.forEach((rd, i) => {
      if (results[i].error) { error = error ?? results[i].error; return; }
      error = error ?? schemaProblem(results[i].doc);
      docs[rd.id] = results[i].doc;
    });
    return { docs, error };
  }

  showSpec(spec, cx) {
    this.seq += 1;
    const seq = this.seq;
    if (!spec) { this.detail = null; cx.notify(); return; }
    this.detail = { spec, docs: {}, loading: spec.reads.length > 0, error: null };
    cx.notify();
    if (spec.reads.length === 0) return;
    cx.spawn(async (cx) => {
      const r = await this.readSpec(spec);
      if (seq !== this.seq) return;
      this.detail = { spec, docs: r.docs, loading: false, error: r.error };
      this.syncFocus();
      cx.notify();
    });
  }

  // After a reload the open detail is read again in place (no flash of "loading").
  refreshDetail(cx) {
    const d = this.detail;
    if (!d || d.spec.reads.length === 0) return;
    const seq = this.seq;
    cx.spawn(async (cx) => {
      const r = await this.readSpec(d.spec);
      if (seq !== this.seq) return;
      this.detail = { spec: d.spec, docs: r.docs, loading: false, error: r.error };
      cx.notify();
    });
  }

  navigate(argv, cx) {
    this.override = argv;
    cx.spawn(async (cx) => { await this.reload(cx); });
  }

  // ---- the space's tabs: the shown copy adds the one a view lacks (§2.2) ---------------------
  async reconcile(cx) {
    if (this.reconciling || checking() || !this.ui || !isShown(this.viewId)) return;
    const space = getSpace();
    if (!space) return;
    if (planTabs(this.ui, getTabs(), liveTabIds(space)).create.length === 0) return;
    this.reconciling = true;
    try {
      await addMissing(this.ui, space, cx);
    } finally {
      this.reconciling = false;
    }
  }

  // ---- harness entry: show a document without loading it -------------------------------------
  seed(f, cx) {
    if (f.flow) { this.flow = new Flow(f.flow, this, cx); return; }
    this.ui = f.ui ?? null;
    this.viewId = f.view ?? this.viewId;
    this.err = f.err ?? null;
    this.title = f.title ?? null;
    this.loaded = true;
    this.pickEntry();
    this.doc = f.doc ?? null;
    this.docErr = f.docErr ?? null;
    this.watchFallback = f.watchFallback === true;
    this.note = f.note ?? "";
    this.help = f.help === true;
    if (this.reg && this.doc && !this.viewProblem()) {
      this.rowsAll = this.reg.rows(this.doc);
      this.at = f.at ?? this.firstSelectable();
      const r = this.shown()[this.at];
      const spec = r && !r.static ? this.reg.open(r) : null;
      if (spec && (spec.reads.length === 0 || f.docs)) this.detail = { spec, docs: f.docs ?? {}, loading: false, error: null };
      if (f.area) { this.area = f.area; this.linkAt = f.linkAt ?? 0; }
    }
  }

  // ---- keys (§2.3) -------------------------------------------------------------------------
  leaveFilter() {
    this.typing = false;
    this.filter.blur();
    this.handle.focus();
  }

  move(delta) {
    const rows = this.shown();
    let i = this.at + delta;
    while (i >= 0 && i < rows.length && rows[i].static) i += delta;
    if (i >= 0 && i < rows.length) this.at = i;
    if (this.reg?.reveal !== false) this.listScroll.scroll_to_item(this.at);
    this.syncFocus();
  }

  jump(n) {
    const entry = this.ui?.views?.[n - 1];
    const tab = entry ? getTabs()[entry.id] : null;
    if (tab) selectTab(tab);
  }

  key(e, cx) {
    // The character the key types where it types one ("C", "?"), else its name ("enter", "tab"). A
    // chord with ctrl, cmd or alt belongs to herdr and its keys.json, not to this view.
    const m = e.modifiers ?? {};
    if (m.control || m.platform || m.alt) return;
    const k = e.key.length === 1 && e.key_char?.length === 1 ? e.key_char : e.key;
    if (this.typing) {
      if (k === "escape") { this.leaveFilter(); cx.stop_propagation(); cx.notify(); }
      return;
    }
    if (this.help) { this.help = false; cx.stop_propagation(); cx.notify(); return; }
    const inDetail = this.area === "detail";
    if (k === "j" || k === "down") {
      if (inDetail) this.linkAt = Math.min(this.links.length - 1, this.linkAt + 1);
      else this.move(1);
    } else if (k === "k" || k === "up") {
      if (inDetail) this.linkAt = Math.max(0, this.linkAt - 1);
      else this.move(-1);
    } else if (k === "enter" || k === "l") {
      if (inDetail) { if (this.links[this.linkAt]) this.openPage(this.links[this.linkAt], cx); } else this.openAt(cx);
    } else if (k === "h" || k === "backspace") {
      if (this.history.length > 0) this.back(cx); else this.area = "list";
    } else if (k === "escape") {
      this.area = "list";
    } else if (k === "tab") {
      this.area = inDetail ? "list" : "detail";
      this.linkAt = 0;
    } else if (k === "/") {
      this.typing = true;
      this.filter.focus();
    } else if (k === "r") {
      cx.spawn(async (cx) => { await this.reload(cx); });
    } else if (k === "?") {
      this.help = true;
    } else if (k === "a") {
      this.actionsPopup();
    } else if (k === "S") {
      this.handoffsPopup();
    } else if (k === "c" || k === "C") {
      this.capture(k === "c", cx);
    } else if (k === "e") {
      this.edit(cx);
    } else if (k === "s") {
      this.showSession(cx);
    } else if (/^[1-9]$/.test(k)) {
      this.jump(Number(k));
    } else {
      const nav = this.reg?.navigation?.(this.doc) ?? [];
      let hit = null;
      for (const n of nav) if (n.mnemonic === k) hit = n;
      if (hit) { this.navigate(hit.argv, cx); cx.stop_propagation(); cx.notify(); return; }
      // An action's mnemonic runs it on the selected item (brain made them unique per item and never
      // one of the keys above).
      let item = null;
      for (const a of this.target().items) if (a.mnemonic && a.mnemonic === k) item = a;
      if (!item) return;
      this.runItem(item, false, cx);
    }
    cx.stop_propagation();
    cx.notify();
  }

  // ---- actions, hand-offs, capture, edit and the session (design v21 §3, §4) ------------------
  // The one target of every key, button, popup and dialog that acts on an item: what the detail panel
  // shows when it shows a page other than the selected row's (a followed link, or a j/k since the
  // last open), else the selected row. `items` are exactly the buttons the panel draws for that
  // page (itemsFor), so a mnemonic, the footer hint, `a`, `S`, `e`, `c` and a dialog's ctx.stem all
  // name the page whose buttons are on screen. {stem, items}.
  target() {
    const r = this.shown()[this.at];
    const d = this.detail;
    const page = d?.spec?.page === true;
    const shown = d?.spec ? { stem: d.spec.stem ?? null, page, doc: page ? d.docs?.page ?? null : null } : null;
    return targetOf(r && !r.static ? r : null, shown);
  }

  // The items of the page document drawn in the detail panel: the target's when it is that page (the
  // selected row's own actions carry brain's one-click `primary`), else the document's.
  itemsFor(pageDoc) {
    const t = this.target();
    return pageDoc?.page?.stem === t.stem ? t.items : itemActions(null, pageDoc);
  }

  flowCtx(stem) {
    return { ui: flowUi(this.ui), stem: stem ?? null, peopleCommand: peopleCommand(this.ui) };
  }

  say(text, cx) {
    this.note = text;
    cx.notify();
  }

  actionsPopup() {
    const t = this.target();
    if (t.items.length > 0) flowMenu(t.items, this.flowCtx(t.stem));
  }

  handoffsPopup() {
    const t = this.target();
    flowMenu(handoffsOf(t.items), this.flowCtx(t.stem));
  }

  // A button, a mnemonic or a popup entry: a hand-off goes to the session, a write opens its dialog.
  runItem(item, shift, cx) {
    if (item.handoff) { this.sendHandoff(item.handoff.key, item.handoff.params ?? {}, shift, cx); return; }
    flowDialog(item, this.flowCtx(this.target().stem));
  }

  sendHandoff(key, params, shift, cx) {
    const f = fillHandoff(this.ui, key, params);
    if (f.error) { this.say(f.error, cx); return; }
    this.say("sending to the session…", cx);
    cx.spawn(async (cx) => {
      const r = await handOff(this.ui, f.text, shift === true, cx);
      this.say(r.message, cx);
      (r.ok ? notices.sent : notices.problem)(r.message);
    });
  }

  showSession(cx) {
    cx.spawn(async (cx) => { this.say((await openSession(this.ui, cx)).message, cx); });
  }

  unlock(cx) {
    cx.spawn(async (cx) => { this.say((await openUnlock(this.ui, cx)).message, cx); });
  }

  edit(cx) {
    const stem = this.target().stem;
    if (!stem) { this.say("select a page to edit first", cx); return; }
    if (this.ui?.store?.state !== "unlocked") { this.say(this.ui?.store?.remedy ?? "the store takes no edits now", cx); return; }
    cx.spawn(async (cx) => { this.say((await openEdit(this.ui, stem, cx)).message, cx); });
  }

  // What `c` captures on: the target's page (its stem), the item the target is (its id) and that
  // item's title as it is on screen (for the dialog's chip; never stored). {stem, item, title}.
  captureTarget() {
    const t = this.target();
    return { stem: t.stem, item: t.ident?.id ?? null, title: t.ident?.title ?? null };
  }

  // `c` captures about the selected item (or into the store module whose tab this is), `C` into the
  // inbox; the dialog shows the target before anything is typed. Both say which view they came from.
  capture(about, _cx) {
    const module = this.doc?.capture ? this.entry?.name ?? null : null;
    const template = module ? this.doc.capture.template ?? null : null;
    const c = about ? this.captureTarget() : { stem: null, item: null, title: null };
    openOverlay({
      mod: "brain-capture", kind: "dialog", width: 540, height: 300,
      props: { about: c.stem, item: c.item, title: c.title, from: this.entry?.id ?? null,
        module: about ? module : null, template: about ? template : null },
    });
  }

  // ---- drawing -----------------------------------------------------------------------------
  // The panel that replaces the body when there is nothing normal to draw, or null.
  notice(u) {
    const t = u.t;
    const bad = guard();
    if (bad) return u.panel("this copy cannot run", [bad], t.blocked);
    if (this.err) return u.panel("brain did not answer", [this.err], t.blocked);
    if (!this.loaded || !this.ui) return u.panel("loading…", [], t.dim);
    const ui = this.ui;
    const skew = this.uiProblem();
    if (skew) return u.panel("brain and this space disagree", [skew], t.blocked);
    const state = ui.store?.state;
    if (state === "off") return u.panel("no brain store", [ui.store.remedy ?? ""], t.muted);
    if (state === "locked") {
      return u.panel("store locked", [ui.store.remedy ?? ""], t.ansi3,
        [["bv-unlock", "Unlock", (_e, cx) => this.unlock(cx), true]]);
    }
    if (!this.entry) {
      let reason = "";
      for (const h of ui.hidden ?? []) if (h.id === this.viewId) reason = h.reason;
      return u.panel(`this store has no ${this.title ?? words(this.viewId)}`, reason ? [reason] : [], t.muted);
    }
    if (!this.reg) {
      return u.panel("this view needs a newer brain space", [`view kind: ${this.entry.kind}`, "rebuild (darwin-rebuild / nixos-rebuild switch)"], t.ansi3);
    }
    if (this.docErr) return u.panel("brain could not read this view", [this.docErr], t.blocked);
    if (!this.doc) return u.panel("loading…", [], t.dim);
    const problem = this.viewProblem();
    if (problem) return u.panel("brain and this space disagree", [problem], t.blocked);
    return null;
  }

  banners(u) {
    const out = [];
    const ui = this.ui;
    if (ui?.store?.state === "plain") out.push(u.banner("b-plain", ui.store.remedy ?? "this store is not encrypted", u.t.ansi3));
    const newer = storeSkew(ui);
    if (newer) out.push(u.banner("b-newer", newer, u.t.blocked));
    // A contract at another major silences only the views that render it (their panel says why), but
    // every other view carries the banner too, so the skew is never learnt by opening the one view.
    if (ui && !this.uiProblem()) skewOf(ui).forEach((sk, i) => out.push(u.banner(`b-skew-${i}`, skewText(sk), u.t.blocked)));
    if (this.watchFallback) out.push(u.banner("b-watch", "this folder is too large to watch: refreshing every 60 s", u.t.dim));
    return out;
  }

  header(u) {
    const t = u.t;
    const title = this.entry?.title ?? this.title ?? words(this.viewId);
    const headline = this.doc && this.reg?.headline ? this.reg.headline(this.doc) : "";
    const extra = this.doc && this.reg?.buttons ? this.reg.buttons(this.doc) : [];
    return h_flex().px(12).py(8).gap(10).items_center().border_b_1().border_color(t.input)
      .child(div().text_size(15).font_semibold().flex_none().child(`brain · ${title}`))
      .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.muted).child(headline ?? ""))
      .when(Boolean(SCRATCH_STORE), (el) => el.child(div().text_size(11).text_color(t.accent).flex_none()
        .child(`store: ${SCRATCH_STORE}`)))
      .children(extra.map((b, i) => u.btn(`bv-x-${i}`, b.label,
        (e, cx) => this.sendHandoff(b.handoff.key, b.handoff.params ?? {}, e?.modifiers?.shift === true, cx))))
      .child(u.btn("bv-capture", "capture (c)", (_e, cx) => this.capture(true, cx)))
      .child(u.btn("bv-session", "session (s)", (_e, cx) => this.showSession(cx)))
      .child(u.btn("bv-refresh", "↻ refresh (r)", (_e, cx) => cx.spawn(async (cx) => { await this.reload(cx); })));
  }

  footer(u) {
    const t = u.t;
    const when = this.doc?.generated_at ? `loaded ${String(this.doc.generated_at).slice(11, 19)}` : "";
    const keys = mnemonicHint(this.target().items);
    return h_flex().px(12).py(4).gap(12).border_t_1().border_color(t.input).text_size(11).text_color(t.dim)
      .child(div().flex_none().child("j/k move · enter open · a actions · c capture · e edit · s session · / filter · ? keys"))
      .when(keys !== "", (el) => el.child(div().flex_none().text_color(t.accent).child(keys)))
      .child(div().flex_1().min_w(0).truncate().text_color(t.muted).child(this.note || when));
  }

  filterRow(u) {
    const t = u.t;
    return div().p(8).child(Input.new(this.filter).h(28).px(8).rounded(7).border_1()
      .border_color(t.input).bg(t.raised).text_size(12));
  }

  listPane(u, rows) {
    const t = u.t, reg = this.reg;
    if (reg.main) return reg.main(this, u, this.doc, rows);
    const els = rows.map((r, i) => {
      const inner = reg.row(r, i === this.at, u);
      if (r.static) return div().id(`r-${i}`).child(inner);
      return div().id(`r-${i}`).rounded(6).cursor_pointer().hover((s) => s.bg(t.hover))
        .on_click((_e, cx) => this.selectRow(i, cx))
        .on_mouse_down("right", (_e, cx) => { this.selectRow(i, cx); this.actionsPopup(); })
        .child(inner);
    });
    return v_flex().size_full().min_h(0)
      .when(Boolean(reg.top), (el) => el.child(reg.top(this.doc, u)))
      .child(u.scroll("bv-list", els.length > 0 ? els : [div().p(16).text_color(t.dim).child(reg.empty)], this.listScroll));
  }

  detailPane(u) {
    const t = u.t, d = this.detail;
    const back = this.history.length > 0
      ? h_flex().px(12).py(6).gap(8).items_center().border_b_1().border_color(t.input)
        .child(u.btn("bv-back", "← back (h)", (_e, cx) => this.back(cx)))
      : null;
    let content;
    if (this.help) {
      content = v_flex().p(16).gap(6).child(div().text_size(14).font_semibold().child("Keys"))
        .children(KEY_HELP.map(([k, what], i) => h_flex().id(`kh-${i}`).gap(12).text_size(12.5)
          .child(div().w(96).flex_none().text_color(t.accent).child(k)).child(div().child(what))))
        .children((this.reg?.navigation?.(this.doc) ?? []).map((n, i) => h_flex().id(`kn-${i}`).gap(12).text_size(12.5)
          .child(div().w(96).flex_none().text_color(t.accent).child(n.mnemonic)).child(div().child(n.label))));
    } else if (!d) {
      content = v_flex().p(20).text_color(t.dim).text_size(13).child("Select an item (j/k, enter) to open it here.");
    } else if (d.loading) {
      content = div().p(20).text_color(t.dim).child("loading…");
    } else if (d.error) {
      content = div().p(20).text_color(t.blocked).text_size(12.5).child(d.error);
    } else {
      content = d.spec.draw(this, u, d.docs, d.spec);
    }
    return v_flex().size_full().min_h(0)
      .when(Boolean(back), (el) => el.child(back))
      .child(div().flex_1().min_h(0).child(content));
  }

  render(cx) {
    if (this.flow) {
      const fu = kit(this);
      return v_flex().id("brain-flow").track_focus(this.handle).on_key_down((e, cx) => this.flow.key(e, cx))
        .size_full().bg(fu.t.popover).text_color(fu.t.foreground).child(this.flow.render(fu));
    }
    const u = kit(this), t = u.t;
    this.links = [];
    const notice = this.notice(u);
    let body;
    if (notice) {
      body = notice;
    } else {
      const rows = this.shown();
      if (this.at >= rows.length) this.at = Math.max(0, rows.length - 1);
      const narrowList = this.reg.layout === "narrow";
      const detailW = narrowList ? null : Math.max(420, Math.round(this.width * 0.5));
      const left = narrowList
        ? v_flex().w(250).h_full().min_h(0).border_r_1().border_color(t.input).child(this.filterRow(u)).child(this.listPane(u, rows))
        : v_flex().flex_1().min_w(0).h_full().min_h(0).child(this.filterRow(u)).child(this.listPane(u, rows));
      const right = v_flex().h_full().min_h(0).border_l_1()
        .border_color(this.area === "detail" ? t.accent : t.input)
        .when(narrowList, (el) => el.flex_1().min_w(0))
        .when(!narrowList, (el) => el.w(detailW))
        .child(this.detailPane(u));
      body = div().flex().flex_row().items_start().flex_1().min_h(0).child(left).child(right);
    }
    return v_flex().id("brain-view").track_focus(this.handle).on_key_down((e, cx) => this.key(e, cx))
      .on_size_change((size, cx) => { if (Math.abs(size.width - this.width) > 8) { this.width = size.width; cx.notify(); } })
      .size_full().bg(t.background).text_color(t.foreground)
      .child(this.header(u))
      .children(this.banners(u))
      .child(div().flex_1().min_h(0).flex().flex_col().child(body))
      .child(this.footer(u));
  }
}
