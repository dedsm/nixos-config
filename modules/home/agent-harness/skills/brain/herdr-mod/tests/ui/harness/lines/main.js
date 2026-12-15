// Render-snapshot harness for the pure decisions of the actions package, printed as lines: what a
// hand-off does with the terminals herdr reports, whether ctrl-shift-s opens or closes the strip, which space is the brain's, when an edit tab is closed, the toast texts, the
// hand-off texts and the argv the dialogs build. One render prints every decision table, each a block
// headed by its name (`lines-<kind>`). fixture.js is written by tests/ui/run.py.
import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { captureArgv, chipsFor, previewLine, whereLine } from "./capture.js";
import { fillArgv } from "./flow.js";
import { pickSpace } from "./tabs.js";
import { targetOf } from "./actions.js";
import { fillHandoff } from "./handoffs.js";
import { doneText, removedText, savedText, sentText } from "./notices.js";
import { closePlan, planText, sessionPlan, stripPlan } from "./session.js";
import FIXTURE from "./fixture.js";

const KINDS = {
  session: (c) => planText(sessionPlan(c.store, c.terms)),
  space: (c) => String(pickSpace(c.known, c.spaces, c.panes, c.labelled)),
  close: (c) => closePlan(c.seen, c.term, c.age ?? null),
  strip: (c) => JSON.stringify(stripPlan(c.focus, c.strip)),
  target: (c) => {
    const t = targetOf(c.row, c.shown ?? null);
    return `${t.stem} | ${t.items.map((a) => `${a.mnemonic ?? "-"} ${a.label} ${a.handoff ? `hand-off ${a.handoff.key}` : (a.argv ?? []).join(" ")}`).join("; ")}`;
  },
  toast: (c) => JSON.stringify([savedText(c.about), removedText(), doneText(c.message), sentText(c.message)]),
  handoff: (c) => { const r = fillHandoff(c.ui, c.key, c.params); return r.error ?? r.text; },
  argv: (c) => JSON.stringify(fillArgv(c.argv, c.value)),
  capture: (c) => JSON.stringify(captureArgv(c.chip, c.text, c.from ?? null)),
  preview: (c) => previewLine(c.template, c.text),
  where: (c) => whereLine(c.where, c.chip),
  chips: (c) => JSON.stringify(chipsFor(c.args).map((x) => x.label)),
};

export default class Lines extends View {
  render(_cx) {
    return v_flex().size_full().children(FIXTURE.tables.map((table) => {
      const lines = table.cases.map((c) => `${c.name}: ${KINDS[table.kind](c)}`);
      return v_flex().id(`lines-${table.kind}`)
        .child(div().id("hd").child(`lines-${table.kind}`))
        .children(lines.map((l, i) => div().id(`ln-${i}`).child(l)));
    }));
  }
}
