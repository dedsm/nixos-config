// Render-snapshot harness for the pure decisions of the actions package, printed as lines: what a
// hand-off does with the terminals herdr reports, whether ctrl-shift-s opens or closes the strip, when an edit tab is closed, the toast texts, the
// hand-off texts and the argv the dialogs build. fixture.js is written by tests/ui/run.py.
import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { captureArgv, chipsFor, isLong, previewLine } from "./capture.js";
import { fillArgv } from "./flow.js";
import { targetOf } from "./actions.js";
import { fillHandoff } from "./handoffs.js";
import { doneText, removedText, savedText, sentText } from "./notices.js";
import { closePlan, planText, sessionPlan, stripPlan } from "./session.js";
import FIXTURE from "./fixture.js";

const KINDS = {
  session: (c) => planText(sessionPlan(c.store, c.terms)),
  close: (c) => closePlan(c.seen, c.term, c.age ?? null),
  strip: (c) => JSON.stringify(stripPlan(c.focus, c.strip)),
  target: (c) => {
    const t = targetOf(c.row, c.shown ?? null);
    return `${t.stem} | ${t.items.map((a) => `${a.mnemonic ?? "-"} ${a.label} ${a.handoff ? `hand-off ${a.handoff.key}` : (a.argv ?? []).join(" ")}`).join("; ")}`;
  },
  toast: (c) => JSON.stringify([savedText(c.about), removedText(), doneText(c.message), sentText(c.message)]),
  handoff: (c) => { const r = fillHandoff(c.ui, c.key, c.params); return r.error ?? r.text; },
  argv: (c) => JSON.stringify(fillArgv(c.argv, c.value)),
  capture: (c) => JSON.stringify(captureArgv(c.chip, c.text, c.raw ?? null)),
  long: (c) => String(isLong(c.text, c.over)),
  preview: (c) => previewLine(c.template, c.text, c.stem),
  chips: (c) => JSON.stringify(chipsFor(c.args).map((x) => x.label)),
};

export default class Lines extends View {
  render(_cx) {
    const lines = FIXTURE.cases.map((c) => `${c.name}: ${KINDS[FIXTURE.kind](c)}`);
    return v_flex().size_full().children(lines.map((l, i) => div().id(`ln-${i}`).child(l)));
  }
}
