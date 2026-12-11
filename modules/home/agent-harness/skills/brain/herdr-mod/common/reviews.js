// Reviews: brain.reviews/1 (one entry per subject: yourself first, then people with a review cycle,
// a review page or an evidence page). The detail reads the subject's next review (brain.perf/1: the
// assembled window) and its evidence lines (brain.evidence/1).
import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { actionBar } from "./actions.js";
import { nameOf, rel } from "./ui.js";

export function rows(doc) {
  const out = [];
  doc.subjects.forEach((s, n) => out.push({ key: `subject-${n}`, subject: s, text: s.title, actions: s.actions ?? [],
    stem: s.subject?.stem ?? null }));
  return out;
}

export function row(r, sel, u) {
  const t = u.t, s = r.subject;
  return v_flex().mx(4).my(3).p(10).gap(4).rounded(8).border_1()
    .border_color(sel ? t.accent : t.border).bg(sel ? t.selected : t.surface)
    .child(div().text_size(13.5).font_semibold().truncate().child(s.title))
    .when(Boolean(s.next), (el) => el.child(h_flex().gap(8).text_size(12)
      .child(div().text_color(t.muted).child(`next: ${s.next.title}`))
      .child(div().text_color(t.dim).child(`${s.next.due ?? "no date"} · ${rel(s.next.days_until)}`))
      .child(u.pill(`${s.next.in_window} in window`))))
    .when(Boolean(s.evidence), (el) => el.child(div().text_size(11.5).text_color(t.dim)
      .child(`${s.evidence.count} evidence lines${s.evidence.latest ? ` · latest ${s.evidence.latest.date}` : ""}`)))
    .when(Boolean(s.cycle), (el) => el.child(div().text_size(11.5)
      // scan-allow-begin:tone_key
      .text_color(s.cycle.missing ? u.tone("overdue") : t.dim)
      // scan-allow-end:tone_key
      .child(`cycle: next ${s.cycle.next_date ?? "—"}${s.cycle.missing ? " · no review page yet" : ""}`)));
}

const lines = (u, id, list, render) => v_flex().gap(2).children(list.map((x, i) =>
  h_flex().id(`${id}-${i}`).gap(8).text_size(12).child(render(x))));

function drawSubject(host, u, docs, spec) {
  const t = u.t, s = spec.local;
  const sec = (label, body) => v_flex().gap(3).child(u.label(label)).child(body);
  const perf = docs.perf, ev = docs.evidence;
  return v_flex().size_full().min_h(0).overflow_y_scroll().p(16).gap(12)
    .child(div().text_size(17).font_semibold().child(s.title))
    .when(s.actions.length > 0, (el) => el.child(actionBar(host, u, "rs", s.actions)))
    .child(sec("review pages", s.reviews.length === 0 ? u.note("no review page")
      : lines(u, "rv", s.reviews, (x) => h_flex().gap(8)
        .child(u.link(`rl-${x.stem}`, nameOf(x), x.stem))
        .child(div().text_color(t.dim).child(`${x.due ?? "no date"} · ${rel(x.days_until)}`))
        .child(u.pill(x.status, u.tone(x.status))))))
    .when(Boolean(perf), (el) => el.child(sec(`next review window · ${perf.window.from} → ${perf.window.to}`,
      perf.evidence.length === 0 ? u.note("no evidence in the window")
        : lines(u, "pe", perf.evidence, (x) => h_flex().gap(8)
          .child(div().w(78).flex_none().text_color(t.dim).child(x.date))
          .child(div().flex_1().min_w(0).child(x.text))))))
    .when(Boolean(perf) && perf.pages.length > 0, (el) => el.child(sec("work in the window",
      lines(u, "pp", perf.pages, (x) => h_flex().gap(8)
        .child(div().flex_1().min_w(0).child(x.title))
        .when(Boolean(x.status), (e2) => e2.child(u.pill(x.status, u.tone(x.status))))))))
    .child(sec("evidence lines", !ev || ev.lines.length === 0 ? u.note("no evidence lines")
      : lines(u, "el", ev.lines, (x) => h_flex().gap(8)
        .child(div().w(78).flex_none().text_color(t.dim).child(x.date))
        .child(div().flex_1().min_w(0).child(x.text))
        .when(Boolean(x.from), (el) => el.child(u.link(`ef-${x.date}-${x.from.stem}`, nameOf(x.from), x.from.stem))))));
}

export function open(r) {
  const s = r.subject;
  // scan-allow-begin:verbs
  const reads = [{ id: "evidence", argv: s.subject ? ["evidence", s.subject.stem, "--list", "--json"] : ["evidence", "--list", "--json"] }];
  // scan-allow-end:verbs
  if (s.next) reads.unshift({ id: "perf", argv: ["perf", s.next.stem, "--json"] });
  return { stem: s.next?.stem ?? null, needs: s.next ? ["brain.perf", "brain.evidence"] : ["brain.evidence"],
           reads, local: s, draw: drawSubject };
}

export const needs = ["brain.reviews"];
export const layout = "half";
export const empty = "no review subjects";
