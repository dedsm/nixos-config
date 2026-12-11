// What happens after a button, a mnemonic or an entry of the actions popup (design v21 §3): the popup
// itself (`menu`), and the dialog that runs one write (`run`): its input, its confirmation, the
// running state, and a refusal with its remedy. Both are shown by a copy of the `brain` mod opened
// as an overlay with `props.flow`; everything they offer came from a document's `actions`, and the
// write is brain's: `brain do --json <argv>` computes its write set, refuses, commits and rolls back.
//
// `ctx` (small, JSON, no titles): {ui: {store, session, handoffs}, stem, peopleCommand}.
import { div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { closeOverlay, openOverlay, props, run } from "herdr";
import { docSkew, readBrain, skewText, writeBrain } from "./data.js";
import { fillHandoff } from "./handoffs.js";
import * as notices from "./notices.js";
import { putFocus } from "./state.js";
import { handOff, openSession, openUnlock } from "./session.js";
import { nameOf, narrow, own, plain } from "./ui.js";

// scan-allow-begin:input_types
// The input types that pick from a page list, and whether the list is narrowed to people.
const PICKERS = { page: false, person: true };
// scan-allow-end:input_types
const picker = (input) => own(PICKERS, input?.type);

// "{value}" is the only placeholder an action's argv has (design §3.1).
export const fillArgv = (argv, value) => argv.map((a) => (a.includes("{value}") ? a.split("{value}").join(value) : a));

// An action that needs nothing from the person but a click runs at once; one with an input or a
// confirm opens its dialog first.
export const needsDialog = (a) => Boolean(a.input) || Boolean(a.confirm);

export const flowDialog = (action, ctx) => openOverlay({
  mod: "brain", props: { flow: { type: "run", action, ctx } }, kind: "dialog", width: 480, height: 330,
});

export const flowMenu = (items, ctx, at) => openOverlay({
  mod: "brain", props: { flow: { type: "menu", items, ctx } }, kind: "popup", at: at ?? "pointer",
});

// How a refusal is worded and what it offers, by code. brain's `message` and `remedy` are shown as
// they came; the code only picks the buttons. Anything not listed shows the generic set.
const OFFER_UNLOCK = new Set(["locked"]);

export class Flow {
  constructor(spec, host, cx) {
    this.spec = spec;
    this.host = host;
    this.ctx = spec.ctx ?? {};
    this.action = spec.action ?? null;
    this.phase = "menu";
    this.value = "";
    this.choiceAt = 0;
    this.pages = null;
    this.pageAt = 0;
    this.result = null;
    this.error = null;
    this.note = "";
    this.field = null;
    if (spec.type === "run") {
      this.phase = "input";
      const input = this.action?.input;
      if (!input) this.phase = this.action?.confirm ? "confirm" : "running";
      if (input) this.startInput(input, cx);
    }
    if (spec.seed) this.seed(spec.seed);
    else if (this.phase === "running") this.execute(cx);
  }

  seed(s) {
    this.phase = s.phase ?? this.phase;
    this.value = s.value ?? this.value;
    this.choiceAt = s.choiceAt ?? this.choiceAt;
    this.pages = s.pages ?? this.pages;
    this.result = s.result ?? null;
    this.error = s.error ?? null;
    this.note = s.note ?? "";
    if (this.field && s.value !== undefined) this.field.set_value(s.value);
  }

  // ---- the input phase ----------------------------------------------------------------------
  startInput(input, cx) {
    const kind = input.type;
    const choices = input.choices ?? [];
    if (kind === "enum") {
      const at = choices.indexOf(input.default);
      this.choiceAt = at >= 0 ? at : 0;
      return;
    }
    const text = picker(input) !== undefined ? "" : (input.default ?? "");
    this.field = InputState.new({ value: text, placeholder: input.name ?? "" });
    this.field.on("submit", (_e, cx2) => this.advance(cx2));
    this.field.on("change", (_e, cx2) => { this.pageAt = 0; cx2.notify(); });
    if (picker(input) !== undefined) this.loadPages(input, cx);
    this.field.focus();
  }

  loadPages(input, cx) {
    const argv = picker(input) === true && this.ctx.peopleCommand ? this.ctx.peopleCommand
      : ["pages", ...(input.kinds?.length === 1 ? ["--kind", input.kinds[0]] : []), "--json"];
    cx.spawn(async (cx2) => {
      const r = await readBrain(argv);
      this.pages = r.error ? [] : r.doc.pages.map((p) => ({ text: `${nameOf(p)} ${p.stem}`, page: p }));
      if (r.error) this.error = r.error;
      cx2.notify();
    });
  }

  shownPages() {
    return narrow(this.pages ?? [], this.field?.value() ?? "");
  }

  chosen() {
    const input = this.action.input;
    if (input.type === "enum") return input.choices[this.choiceAt] ?? "";
    if (picker(input) !== undefined) return this.shownPages()[this.pageAt]?.page.stem ?? "";
    return this.field.value();
  }

  // The field is not drawn after the input phase: give the keyboard back to the dialog, whose keys
  // (enter, y, n) answer the confirmation, the refusal and the error.
  releaseField() {
    this.field?.blur();
    this.host?.handle?.focus();
  }

  // Input -> confirm -> running.
  advance(cx) {
    if (this.phase === "input") {
      this.value = this.chosen();
      this.releaseField();
      if (this.action.confirm) { this.phase = "confirm"; cx.notify(); return; }
      this.execute(cx);
    } else if (this.phase === "confirm") {
      this.execute(cx);
    }
    cx.notify();
  }

  // The write itself. A refusal is a document (nothing changed); a timeout is not repeated.
  execute(cx) {
    this.phase = "running";
    const argv = fillArgv(this.action.argv, this.value);
    cx.spawn(async (cx2) => {
      const r = await writeBrain(["do", "--json", ...argv]);
      if (r.timedOut) {
        this.phase = "error";
        this.error = "brain did not answer in time. Nothing was repeated: look at the page before trying again.";
      } else if (r.error) {
        this.phase = "error";
        this.error = r.error;
      } else if (docSkew(r.doc, "brain.write")) {
        this.phase = "error";
        const s = docSkew(r.doc, "brain.write");
        this.error = skewText(s);
      } else if (r.doc.ok === true) {
        const push = r.doc.push?.state === "failed" ? ` · not pushed: ${r.doc.push.detail ?? "see brain"}` : "";
        notices.done(`${r.doc.commit?.message ?? ""}${push}`);
        this.close();
        return;
      } else {
        this.phase = "refused";
        this.result = r.doc.refusal ?? { code: "internal", message: "brain refused without saying why", remedy: null };
      }
      cx2.notify();
    });
  }

  close() {
    const id = props()?.overlay;
    if (id) closeOverlay(id);
  }

  // ---- the menu -----------------------------------------------------------------------------
  pick(item, shift, cx) {
    if (item.handoff) {
      const f = fillHandoff(this.ctx.ui, item.handoff.key, item.handoff.params ?? {});
      if (f.error) { this.note = f.error; cx.notify(); return; }
      cx.spawn(async (cx2) => {
        const r = await handOff(this.ctx.ui, f.text, shift === true, cx2);
        (r.ok ? notices.sent : notices.problem)(r.message);
        this.close();
      });
      return;
    }
    this.close();
    flowDialog(item, this.ctx);
  }

  // ---- keys ---------------------------------------------------------------------------------
  key(e, cx) {
    const k = e.key;
    if (this.spec.type === "menu") {
      for (const it of this.spec.items) {
        if (it.mnemonic && it.mnemonic === k) { this.pick(it, e.modifiers?.shift === true, cx); cx.stop_propagation(); return; }
      }
      return;
    }
    if (this.phase === "input") {
      const input = this.action.input;
      if (input.type === "enum") {
        if (k === "j" || k === "down") this.choiceAt = Math.min(input.choices.length - 1, this.choiceAt + 1);
        else if (k === "k" || k === "up") this.choiceAt = Math.max(0, this.choiceAt - 1);
        else if (k === "enter") this.advance(cx);
        else return;
      } else if (picker(input) !== undefined) {
        const n = this.shownPages().length;
        if (k === "down") this.pageAt = Math.min(n - 1, this.pageAt + 1);
        else if (k === "up") this.pageAt = Math.max(0, this.pageAt - 1);
        else return;
      } else {
        return;
      }
    } else if (this.phase === "confirm") {
      if (k === "enter" || k === "y") this.advance(cx);
      else if (k === "n") this.close();
      else return;
    } else if (this.phase === "refused" || this.phase === "error") {
      if (k === "enter") this.close();
      else return;
    } else {
      return;
    }
    cx.stop_propagation();
    cx.notify();
  }

  // ---- drawing ------------------------------------------------------------------------------
  render(u) {
    return this.spec.type === "menu" ? this.drawMenu(u) : this.drawRun(u);
  }

  drawMenu(u) {
    const t = u.t;
    const items = this.spec.items;
    return v_flex().size_full().bg(t.popover).p(10).gap(4)
      .child(div().text_size(12).text_color(t.dim).child("Actions"))
      .children(items.length === 0 ? [div().text_size(12.5).text_color(t.muted).child("none for this item")]
        : items.map((a, i) => h_flex().id(`pa-${i}`).gap(10).px(4).py(2).rounded(4).text_size(12.5).cursor_pointer()
          .hover((s) => s.bg(t.hover)).on_click((e, cx) => this.pick(a, e.modifiers?.shift === true, cx))
          .child(div().w(18).flex_none().text_color(t.accent).child(a.mnemonic ?? ""))
          .child(div().flex_1().min_w(0).truncate().child(a.label))))
      .when(this.note !== "", (el) => el.child(div().text_size(11.5).text_color(t.blocked).child(this.note)))
      .child(div().text_size(10.5).text_color(t.dim).child("shift-click sends a hand-off and shows the session"));
  }

  frame(u, title, ...children) {
    const t = u.t;
    return v_flex().size_full().bg(t.popover).p(16).gap(10)
      .child(div().text_size(15).font_semibold().child(title))
      .children(children);
  }

  buttons(u, list) {
    return h_flex().gap(8).items_center().children(list.map(([id, label, act, primary]) => u.btn(id, label, act, primary)));
  }

  drawRun(u) {
    const t = u.t, a = this.action;
    const cancel = ["fl-cancel", "Cancel (esc)", () => this.close()];
    if (this.phase === "input") return this.drawInput(u);
    if (this.phase === "confirm") {
      return this.frame(u, a.label,
        div().text_size(13).child(a.confirm),
        this.buttons(u, [["fl-yes", "Yes (enter)", (_e, cx) => this.advance(cx), true], cancel]));
    }
    if (this.phase === "running") return this.frame(u, a.label, div().text_size(13).text_color(t.dim).child("running…"));
    if (this.phase === "error") {
      return this.frame(u, "Not done", div().text_size(12.5).text_color(t.blocked).child(this.error ?? ""),
        this.buttons(u, [["fl-ok", "Close (enter)", () => this.close(), true]]));
    }
    return this.drawRefusal(u);
  }

  drawInput(u) {
    const t = u.t, a = this.action, input = a.input;
    const go = ["fl-run", `${a.label} (enter)`, (_e, cx) => this.advance(cx), true];
    const cancel = ["fl-cancel", "Cancel (esc)", () => this.close()];
    let body;
    if (input.type === "enum") {
      body = v_flex().gap(2).children(input.choices.map((c, i) => h_flex().id(`ch-${i}`).px(8).py(4).rounded(5).text_size(13)
        .cursor_pointer().hover((s) => s.bg(t.hover))
        .when(i === this.choiceAt, (el) => el.bg(t.selected))
        .on_click((_e, cx) => { this.choiceAt = i; cx.notify(); })
        .child(plain(c))));
    } else if (picker(input) !== undefined) {
      const shown = this.shownPages();
      body = v_flex().gap(6).flex_1().min_h(0)
        .child(Input.new(this.field).h(28).px(8).rounded(7).border_1().border_color(t.input).bg(t.raised).text_size(12.5))
        .child(this.pages === null ? div().text_size(12).text_color(t.dim).child("loading…")
          : v_flex().id("fl-pages").gap(1).h(150).overflow_y_scroll().children(shown.map((r, i) => h_flex().id(`pg-${i}`).px(8).py(3).rounded(5)
            .text_size(12.5).cursor_pointer().hover((s) => s.bg(t.hover))
            .when(i === this.pageAt, (el) => el.bg(t.selected))
            .on_click((_e, cx) => { this.pageAt = i; this.advance(cx); })
            .child(nameOf(r.page)))));
    } else {
      body = Input.new(this.field).h(30).px(8).rounded(7).border_1().border_color(t.input).bg(t.raised).text_size(13);
    }
    return this.frame(u, a.label, body, this.buttons(u, [go, cancel]));
  }

  drawRefusal(u) {
    const t = u.t, r = this.result ?? {};
    const ui = this.ctx.ui ?? {};
    const list = [];
    if (OFFER_UNLOCK.has(r.code)) {
      list.push(["fl-unlock", "Unlock", (_e, cx) => this.unlock(cx), true]);
    }
    if (r.remedy) list.push(["fl-copy", "Copy remedy", (_e, cx) => { cx.write_to_clipboard(r.remedy); this.note = "copied"; cx.notify(); }]);
    if (this.ctx.stem) list.push(["fl-show", "Show page", () => this.showPage()]);
    if (ui.session) list.push(["fl-session", "Open session", (_e, cx) => this.session(cx)]);
    list.push(["fl-close", "Close (enter)", () => this.close(), list.length === 0]);
    return this.frame(u, `Not done: ${plain(r.code ?? "")}`,
      div().text_size(13).child(r.message ?? ""),
      r.remedy ? v_flex().gap(2).child(div().text_size(11).text_color(t.dim).child("REMEDY"))
        .child(div().text_size(12.5).text_color(t.accent).child(r.remedy)) : div(),
      this.note !== "" ? div().text_size(11.5).text_color(t.dim).child(this.note) : div(),
      this.buttons(u, list));
  }

  unlock(cx) {
    cx.spawn(async (cx2) => { await openUnlock(this.ctx.ui, cx2); this.close(); });
  }

  session(cx) {
    cx.spawn(async (cx2) => { await openSession(this.ctx.ui, cx2); this.close(); });
  }

  // A mod command takes no argument (herdr's `<mod>.<command>`), so the stem goes in shared() first.
  showPage() {
    putFocus(this.ctx.stem);
    run("brain.show");
    this.close();
  }
}
