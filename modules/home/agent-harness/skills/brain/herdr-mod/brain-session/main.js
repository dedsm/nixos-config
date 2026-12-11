// Brain: session. The tiny overlay behind ctrl-shift-s and the palette entry "Brain: session": shows the
// store's session over whatever tab is in front (a full-width strip that takes the keyboard), or
// closes that strip when it is up, then closes itself. The decision and the strip are session.js's
// (stripPlan, closeStripIfUp, showStrip); this file only runs them and says what went wrong.
import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { checking, closeOverlay, props } from "herdr";
import { MAJORS, parseSchema, readBrain, skewText } from "./data.js";
import { closeStripIfUp, findSessionTerminal, showStrip } from "./session.js";
import { kit } from "./ui.js";

export default class BrainSession extends View {
  init(_props, cx) {
    this.phase = "working";
    this.message = "Opening the session…";
    if (checking()) return;
    if (closeStripIfUp()) { this.done(cx); return; }
    cx.spawn(async (cx) => { await this.toggle(cx); });
  }

  // The overlay closes last: closing it ends this copy's tasks.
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

  async toggle(cx) {
    const r = await readBrain(["ui", "--json"]);
    if (r.error) { this.fail(r.error, cx); return; }
    const s = parseSchema(r.doc.schema);
    if (!s || s.name !== "brain.ui" || s.major !== MAJORS["brain.ui"]) {
      this.fail(skewText({ name: "brain.ui", cli: s?.major ?? "?", mod: MAJORS["brain.ui"] }), cx);
      return;
    }
    const t = await findSessionTerminal(r.doc, cx);
    if (!t.ok) { this.fail(t.message, cx); return; }
    // close this dialog first, then open the strip in the same step: the strip then has the keyboard
    this.done(cx);
    showStrip(t.terminal);
  }

  render(_cx) {
    const u = kit(this), t = u.t;
    return v_flex().size_full().bg(t.popover).p(20).gap(12).justify_center()
      .child(div().text_size(15).font_semibold().child("Brain"))
      .child(div().text_size(12.5).text_color(this.phase === "error" ? t.blocked : t.muted).child(this.message))
      .when(this.phase === "error", (el) => el.child(h_flex().gap(8)
        .child(u.btn("bs-ok", "Close", (_e, cx) => this.done(cx)))));
  }
}
