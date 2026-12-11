// Inbox: brain.inbox/1. The capture files of raw/inbox/ (another session's uncommitted capture is
// shown dimmed), then the raw files nobody has digested yet. The entry's text comes from brain; the
// mod never reads the file.
import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { drawFacts, factRow } from "./page.js";
import { actionBar } from "./actions.js";
import { nameOf } from "./ui.js";

export function rows(doc) {
  const out = [];
  for (const e of doc.entries) out.push({ key: e.id, entry: e, text: `${e.text} ${e.stamp}`, actions: e.actions ?? [], stem: null });
  if (doc.captures.length > 0) out.push({ key: "h-captures", heading: "Captured files not yet filed", text: "", static: true });
  doc.captures.forEach((c, n) => out.push({ key: `cap-${n}`, capture: c, text: c.path, actions: [], stem: null }));
  return out;
}

export function row(r, sel, u) {
  const t = u.t;
  if (r.heading) return u.heading(r.heading);
  const dim = r.entry && r.entry.committed === false;
  const body = r.entry
    ? v_flex().flex_1().min_w(0).gap(1)
      .child(div().text_size(12.5).truncate().child(String(r.entry.text).split(/\s+/).join(" ")))
      .child(div().text_size(11).text_color(t.dim).child(`${r.entry.stamp}${dim ? " · not committed" : ""}`))
    : v_flex().flex_1().min_w(0).gap(1)
      .child(div().text_size(12.5).truncate().child(r.capture.path))
      .child(div().text_size(11).text_color(t.dim).child(r.capture.date ?? ""));
  return h_flex().gap(8).px(8).py(5).rounded(6).items_start()
    .when(sel, (el) => el.bg(t.selected)).opacity(dim ? 0.55 : 1).child(body);
}

function drawEntry(host, u, _docs, spec) {
  const r = spec.local, t = u.t;
  if (r.capture) {
    return drawFacts(host, u, r.capture.path, [], [["date", r.capture.date ?? "—"]],
      u.note("A captured file with no digest page pointing at it yet."));
  }
  const e = r.entry;
  return drawFacts(host, u, e.stamp, e.committed ? [] : [u.pill("not committed", t.ansi3)], [],
    v_flex().gap(8)
      .child(div().text_size(13).child(e.text))
      .when(e.about.length > 0, (el) => el.child(factRow(u, "about", div().flex().flex_row().flex_wrap().gap(8)
        .children(e.about.map((p, i) => u.link(`ab-${i}`, nameOf(p), p.stem))))))
      .when(Boolean(e.item), (el) => el.child(factRow(u, "item", div().text_size(12).child(e.item))))
      .when(Boolean(e.from), (el) => el.child(factRow(u, "view", div().text_size(12).child(e.from))))
      .when(Boolean(e.module), (el) => el.child(factRow(u, "module", div().text_size(12).child(e.module))))
      .when(!e.committed, (el) => el.child(u.note("Another session's capture: not committed yet.")))
      .when(r.actions.length > 0, (el) => el.child(actionBar(host, u, "ie", r.actions))));
}

export function open(r) {
  return { stem: null, needs: [], reads: [], local: r, draw: drawEntry };
}

// Header buttons beyond the standard ones: the document's own (inbox-wide) hand-offs. brain decides
// whether there are any (a locked or plain store, or an empty inbox, has none).
export const buttons = (doc) => doc.actions ?? [];

export const needs = ["brain.inbox"];
export const layout = "half";
export const empty = "the inbox is empty";
