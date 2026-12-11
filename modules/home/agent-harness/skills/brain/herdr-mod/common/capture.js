// Capture (design v21 §4, v22): an action with an explicit target, opened on purpose, never an always-on
// box. The dialog shows where the text will go before anything is typed and commits at once; the toast's
// Undo opens a small dialog listing the recent captures with their text, so two quick captures cannot
// make one Undo remove the other's file without the person seeing which.
//
// brain composes and validates the file (`capture [--about|--item|--from|--module] --commit`): every
// capture is one file, whatever its length. The sentence under the chips comes from brain.ui
// (`capture.where`), the module chip's preview is string substitution into the module's template;
// both are display. The mod has no clock: the time stamp is brain's, written with the file.
import { div, View } from "gpui-kit";
import { v_flex, h_flex, TextareaState, Textarea } from "gpui-base";
import { checking, closeOverlay, props } from "herdr";
import { docSkew, readBrain, skewText, writeBrain } from "./data.js";
import { fillHandoff, FILE } from "./handoffs.js";
import * as notices from "./notices.js";
import { handOff, openUnlock } from "./session.js";
import { addRecent, dropRecent, getFocus, getFocusItem, getRecent } from "./state.js";
import { spaceShown } from "./tabs.js";
import { kit, nameOf } from "./ui.js";

// A module's `capture.template` filled with the text (display only: brain files the text through it).
// A text of several lines is shown on one.
export function previewLine(template, text) {
  const one = String(text).split(/\s+/).join(" ").trim();
  return String(template ?? "").split("{text}").join(one);
}

// The sentence under the chips for a chip: brain's `capture.where` entry with the title or the module
// name put in.
export function whereLine(where, chip) {
  // scan-allow-begin:where_key
  const template = where?.[chip?.id === "about" ? "about" : chip?.id === "module" ? "module" : "inbox"] ?? "";
  // scan-allow-end:where_key
  return String(template).split("{title}").join(chip?.title ?? "").split("{module}").join(chip?.module ?? "");
}

// The chips offered, in the order they cycle: About (when an item or page is focused), the store module
// of the tab the capture was opened from, and the inbox. The About chip carries the page stem (when
// the item has or belongs to a page), the item id and the title as on screen.
export function chipsFor({ aboutStem, aboutItem, aboutTitle, module, moduleTemplate }) {
  const chips = [];
  if (aboutStem || aboutItem) {
    const title = aboutTitle ?? aboutStem ?? aboutItem;
    chips.push({ id: "about", label: `About: ${title}`, title, stem: aboutStem ?? null, item: aboutItem ?? null });
  }
  if (module) chips.push({ id: "module", label: module, module, template: moduleTemplate });
  chips.push({ id: "box", label: "Inbox" });
  return chips;
}

// brain's argv for a write to a chip. Values go with `=` so one that looks like an option stays a value.
export function captureArgv(chip, text, from) {
  const argv = ["capture"];
  if (chip.id === "about") {
    if (chip.stem) argv.push(`--about=${chip.stem}`);
    if (chip.item) argv.push(`--item=${chip.item}`);
  } else if (chip.id === "module") {
    argv.push(`--module=${chip.module}`);
  }
  if (from) argv.push(`--from=${from}`);
  argv.push(`--text=${text}`, "--commit", "--json");
  return argv;
}

export class CaptureDialog extends View {
  init(_props, cx) {
    const p = props() ?? {};
    // opened from a brain pane, props say what is selected there; from a key or the palette there are
    // none, and the shared focus counts only while the brain space is the one shown
    const fromPane = Object.prototype.hasOwnProperty.call(p, "about");
    const focus = !fromPane && spaceShown() ? getFocusItem() : { item: null, view: null };
    this.aboutStem = fromPane ? p.about : (spaceShown() ? getFocus() : null);
    this.aboutItem = fromPane ? p.item ?? null : focus.item;
    this.aboutTitle = fromPane ? p.title ?? null : null;
    this.from = fromPane ? p.from ?? null : focus.view;
    this.module = p.module ?? null;
    this.moduleTemplate = p.template ?? null;
    this.ui = null;
    this.error = null;
    this.refusal = null;
    this.busy = false;
    this.chipAt = 0;
    this.handle = cx.focus_handle();
    // multi-line, so a pasted note keeps its newlines: brain files it as typed
    this.field = TextareaState.new({ value: "", placeholder: "what to capture", rows: 2 });
    this.field.set_auto_grow(2, 6);
    this.field.on("change", (_e, cx2) => cx2.notify());
    this.field.on("submit", (e, cx2) => this.save(e?.secondary === true, cx2));
    this.begin(cx);
  }

  begin(cx) {
    if (checking()) return;
    cx.spawn(async (cx2) => {
      const u = await readBrain(["ui", "--json"]);
      if (u.error) this.error = u.error;
      else this.ui = u.doc;
      if (this.ui && !this.aboutTitle) this.aboutTitle = await this.titleOnScreen();
      this.field.focus();
      cx2.notify();
    });
  }

  // The chip's title when the dialog was opened by a key (no props): the page's, or the title of the
  // item in brain's day. For the chip on screen only (a sensitive page's too); the toast and the
  // hand-offs use the stem.
  async titleOnScreen() {
    if (this.aboutStem) {
      const pg = await readBrain(["page", this.aboutStem, "--json"]);
      return !pg.error && pg.doc.page ? nameOf(pg.doc.page) : null;
    }
    if (this.aboutItem) {
      const d = await readBrain(["day", "--json"]);
      if (d.error) return null;
      const lists = [d.doc.pick.map((p) => p.item), ...Object.values(d.doc.sections)];
      for (const list of lists) for (const i of list) if (i.id === this.aboutItem) return i.title;
    }
    return null;
  }

  chips() {
    return chipsFor({ aboutStem: this.aboutStem, aboutItem: this.aboutItem, aboutTitle: this.aboutTitle,
      module: this.module, moduleTemplate: this.moduleTemplate });
  }

  text() {
    return this.field.value();
  }

  close() {
    const id = props()?.overlay;
    if (id) closeOverlay(id);
  }

  cycle(cx) {
    const n = this.chips().length;
    this.chipAt = (this.chipAt + 1) % n;
    cx.notify();
  }

  // Writes the capture. `send`: also hand the new file to the session (`file_entry`). A refusal keeps
  // the dialog open with the text kept.
  save(send, cx) {
    const text = this.text();
    if (this.busy || text.trim() === "") return;
    const chip = this.chips()[this.chipAt];
    this.busy = true;
    this.refusal = null;
    this.error = null;
    cx.notify();
    cx.spawn(async (cx2) => {
      const r = await writeBrain(captureArgv(chip, text, this.from));
      this.busy = false;
      const skew = r.doc ? docSkew(r.doc, "brain.write") : null;
      if (r.error) this.error = r.timedOut ? "brain did not answer in time. Nothing was repeated: check the inbox before saving again." : r.error;
      else if (skew) this.error = skewText(skew);
      else if (r.doc.ok !== true) this.refusal = r.doc.refusal ?? { code: "internal", message: "brain refused without saying why", remedy: null };
      else {
        const entry = r.doc.ids?.entry ?? null;
        if (entry) addRecent(entry);
        // the toast names the target by its stem, never a title or the text (herdr may keep it)
        notices.saved(chip.id === "about" ? chip.stem : chip.id === "module" ? chip.module : null, entry !== null);
        if (send) await this.sendCapture(r.doc.ids?.path ?? null, cx2);
        this.close();
        return;
      }
      cx2.notify();
    });
  }

  async sendCapture(path, cx) {
    const f = fillHandoff(this.ui, FILE.key, { path });
    if (f.error) { notices.problem(f.error); return; }
    const r = await handOff(this.ui, f.text, false, cx);
    (r.ok ? notices.sent : notices.problem)(r.message);
  }

  unlock(cx) {
    cx.spawn(async (cx2) => { await openUnlock(this.ui, cx2); this.close(); });
  }

  key(e, cx) {
    if (e.key === "tab") { this.cycle(cx); cx.stop_propagation(); return; }
    // a text field takes plain enter for a new line: the platform key or control with enter saves,
    // and shift as well sends the new file to the session (a repeat is ignored while a save is running)
    const m = e.modifiers ?? {};
    if (e.key === "enter" && (m.platform === true || m.control === true)) {
      this.save(m.shift === true, cx);
      cx.stop_propagation();
    }
  }

  render(_cx) {
    const u = kit(this), t = u.t;
    const chips = this.chips();
    const at = Math.min(this.chipAt, chips.length - 1);
    const chip = chips[at];
    const text = this.text();
    const where = chip ? whereLine(this.ui?.capture?.where, chip) : "";
    const preview = chip?.id === "module" && chip.template ? previewLine(chip.template, text) : "";
    const r = this.refusal;
    return v_flex().id("brain-capture").track_focus(this.handle).on_key_down((e, cx) => this.key(e, cx))
      .size_full().bg(t.popover).text_color(t.foreground).p(16).gap(10)
      .child(div().text_size(15).font_semibold().child("Capture"))
      .child(h_flex().gap(8).items_center()
        .child(div().text_size(11.5).text_color(t.dim).child("To:"))
        .children(chips.map((c, i) => h_flex().id(`cc-${i}`).px(8).py(3).rounded(6).border_1().text_size(12).cursor_pointer()
          .border_color(i === at ? t.accent : t.input).bg(i === at ? t.selected : t.raised)
          .on_click((_e, cx) => { this.chipAt = i; cx.notify(); })
          .child(`${i === at ? "● " : ""}${c.label}`)))
        .child(div().flex_1())
        .child(div().text_size(11).text_color(t.dim).child("tab: switch")))
      .child(div().text_size(11.5).text_color(t.dim).child(where))
      .child(Textarea.new(this.field).px(8).py(4).rounded(7).border_1().border_color(t.input).bg(t.raised).text_size(13))
      .when(preview !== "", (el) => el.child(div().text_size(11.5).text_color(t.muted).child(`as filed: ${preview}`)))
      .when(Boolean(this.error), (el) => el.child(div().text_size(12.5).text_color(t.blocked).child(this.error)))
      .when(Boolean(r), (el) => el.child(v_flex().gap(3)
        .child(div().text_size(12.5).text_color(t.blocked).child(`Not saved: ${r.message}`))
        .when(Boolean(r.remedy), (e2) => e2.child(div().text_size(12).text_color(t.accent).child(`Remedy: ${r.remedy}`)))))
      .child(h_flex().gap(8).items_center()
        .child(u.btn("cc-save", "Save (⌘/ctrl-enter)", (_e, cx) => this.save(false, cx), true))
        .child(u.btn("cc-send", "Save & send to the session (⌘/ctrl-shift-enter)", (_e, cx) => this.save(true, cx)))
        .when(Boolean(r) && r.code === "locked", (el) => el.child(u.btn("cc-unlock", "Unlock", (_e, cx) => this.unlock(cx))))
        .child(div().flex_1())
        .child(u.btn("cc-cancel", "Cancel (esc)", () => this.close())));
  }

  // harness entry: show a state without loading anything
  seed(f) {
    this.ui = f.ui ?? null;
    this.aboutStem = f.about ?? null;
    this.aboutItem = f.item ?? null;
    this.aboutTitle = f.title ?? null;
    this.module = f.module ?? null;
    this.moduleTemplate = f.template ?? null;
    this.chipAt = f.chipAt ?? 0;
    this.refusal = f.refusal ?? null;
    this.error = f.error ?? null;
    if (f.text) this.field.set_value(f.text);
  }
}

// ---- the undo dialog ------------------------------------------------------------------------
export class UndoDialog extends View {
  init(_props, cx) {
    this.entries = null;
    this.at = 0;
    this.error = null;
    this.refusal = null;
    this.busy = false;
    this.handle = cx.focus_handle();
    this.begin(cx);
  }

  begin(cx) {
    if (checking()) return;
    cx.spawn(async (cx2) => {
      await this.load();
      this.handle.focus();
      cx2.notify();
    });
  }

  // The recent captures, newest first, that are still in the inbox (brain says which).
  async load() {
    // scan-allow-begin:verbs
    const r = await readBrain(["inbox", "--json"]);
    // scan-allow-end:verbs
    if (r.error) { this.error = r.error; this.entries = []; return; }
    const have = {};
    for (const e of r.doc.entries) have[e.id] = e;
    const out = [];
    for (const id of getRecent()) if (have[id]) out.push(have[id]);
    this.entries = out;
    this.at = 0;
  }

  close() {
    const id = props()?.overlay;
    if (id) closeOverlay(id);
  }

  drop(cx) {
    const e = this.entries?.[this.at];
    if (!e || this.busy) return;
    this.busy = true;
    this.refusal = null;
    cx.notify();
    cx.spawn(async (cx2) => {
      const r = await writeBrain(["capture", "--drop", e.id, "--json"]);
      this.busy = false;
      if (r.error) this.error = r.error;
      else if (r.doc.ok !== true) this.refusal = r.doc.refusal ?? { code: "internal", message: "brain refused without saying why", remedy: null };
      else {
        dropRecent(e.id);
        notices.removed();
        this.close();
        return;
      }
      cx2.notify();
    });
  }

  key(e, cx) {
    const k = e.key;
    const n = this.entries?.length ?? 0;
    if (k === "j" || k === "down") this.at = Math.min(n - 1, this.at + 1);
    else if (k === "k" || k === "up") this.at = Math.max(0, this.at - 1);
    else if (k === "enter") this.drop(cx);
    else return;
    cx.stop_propagation();
    cx.notify();
  }

  render(_cx) {
    const u = kit(this), t = u.t;
    const rows = this.entries ?? [];
    const r = this.refusal;
    return v_flex().id("brain-undo").track_focus(this.handle).on_key_down((e, cx) => this.key(e, cx))
      .size_full().bg(t.popover).text_color(t.foreground).p(16).gap(10)
      .child(div().text_size(15).font_semibold().child("Undo a capture"))
      .child(div().text_size(11.5).text_color(t.dim).child("enter deletes the selected capture from the inbox (a second commit; nothing else changes)"))
      .child(this.entries === null ? div().text_size(12.5).text_color(t.dim).child("loading…")
        : rows.length === 0 ? div().text_size(12.5).text_color(t.dim).child("no recent capture is still in the inbox")
          : v_flex().gap(2).children(rows.map((e, i) => v_flex().id(`ud-${i}`).px(8).py(5).rounded(6).gap(1).cursor_pointer()
            .when(i === this.at, (el) => el.bg(t.selected)).hover((s) => s.bg(t.hover))
            .on_click((_e, cx) => { this.at = i; cx.notify(); })
            .child(div().text_size(12.5).truncate().child(String(e.text).split(/\s+/).join(" ")))
            .child(div().text_size(11).text_color(t.dim).child(e.stamp)))))
      .when(Boolean(this.error), (el) => el.child(div().text_size(12.5).text_color(t.blocked).child(this.error)))
      .when(Boolean(r), (el) => el.child(div().text_size(12.5).text_color(t.blocked).child(`Not removed: ${r.message}`)))
      .child(h_flex().gap(8).items_center()
        .child(u.btn("ud-drop", "Remove (enter)", (_e, cx) => this.drop(cx), true))
        .child(u.btn("ud-close", "Close (esc)", () => this.close())));
  }

  seed(f) {
    this.entries = f.entries ?? [];
    this.at = f.at ?? 0;
    this.error = f.error ?? null;
    this.refusal = f.refusal ?? null;
  }
}
