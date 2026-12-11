// Meetings: brain.series/1 (one entry per series, in the order `day` uses), and for the selected
// series brain.prep/1 (topics, promises, last decisions) with brain.meetings/1 (its meeting pages).
import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { actionBar } from "./actions.js";
import { nameOf, plain, rel } from "./ui.js";

export function rows(doc) {
  const out = [];
  for (const s of doc.series) {
    const names = [];
    for (const w of s.with) names.push(nameOf(w));
    out.push({ key: s.stem, series: s, text: `${s.title} ${names.join(" ")}`, actions: s.actions ?? [], stem: s.stem });
  }
  return out;
}

export function row(r, sel, u) {
  const t = u.t, s = r.series;
  const names = [];
  for (const w of s.with) names.push(nameOf(w));
  return v_flex().mx(4).my(3).p(10).gap(4).rounded(8).border_1()
    .border_color(sel ? t.accent : t.border).bg(sel ? t.selected : t.surface)
    .child(h_flex().gap(8).items_center()
      .child(div().flex_1().min_w(0).truncate().text_size(13.5).font_semibold().child(s.title))
      .when(s.one_to_one === true, (el) => el.child(u.pill("1:1", t.accent)))
      // scan-allow-begin:tone_key
      .when(s.overdue === true, (el) => el.child(u.pill("overdue", u.tone("overdue")))))
      // scan-allow-end:tone_key
    .child(div().text_size(11.5).text_color(t.muted).child(`with ${names.join(", ")} · ${s.cadence_label ?? "no cadence"} · last ${s.last ?? "—"}`))
    .child(h_flex().gap(8).items_center().text_size(12)
      // scan-allow-begin:tone_key
      .child(div().text_color(s.overdue ? u.tone("overdue") : t.foreground).child(`next ${s.next_label ?? s.next ?? "—"}`))
      // scan-allow-end:tone_key
      .child(div().flex_1())
      .child(u.pill(`${s.open_topics} open topics`))
      .child(u.pill(`I owe ${s.owe}`, s.owe > 0 ? t.ansi3 : t.dim))
      .child(u.pill(`they owe ${s.owed}`, t.dim)));
}

const taskList = (u, id, list) => v_flex().gap(2).children(list.map((k, i) =>
  h_flex().id(`${id}-${i}`).gap(8).text_size(12)
    .child(div().flex_1().min_w(0).child(k.summary))
    .when(Boolean(k.due), (el) => el.child(div().text_size(11).text_color(u.t.dim).child(k.due)))));

function drawPrep(host, u, docs) {
  const t = u.t, p = docs.prep, m = docs.list;
  const s = p.series;
  const sec = (label, body) => v_flex().gap(3).child(u.label(label)).child(body);
  return v_flex().size_full().min_h(0).overflow_y_scroll().p(16).gap(12)
    .child(v_flex().gap(4)
      .child(div().text_size(17).font_semibold().child(s.title))
      .child(h_flex().gap(8).flex_wrap().items_center().text_size(12)
        .child(div().text_color(t.dim).child("with"))
        .children(s.with.map((w, i) => u.link(`pw-${i}`, nameOf(w), w.stem)))
        .child(u.pill(s.cadence_label ?? "no cadence"))
        .child(u.pill(`last ${s.last ?? "—"}`))
        // scan-allow-begin:tone_key
        .child(u.pill(`next ${s.next_label ?? s.next ?? "—"}`, s.overdue ? u.tone("overdue") : null)))
        // scan-allow-end:tone_key
      .child(div().text_size(11.5).text_color(t.dim).child(`series page: `).child(u.link("pw-series", nameOf(s), s.stem)))
      .when(p.actions.length > 0, (el) => el.child(actionBar(host, u, "ms", p.actions))))
    .child(sec("topics", p.topics.length === 0 ? u.note("none open")
      : v_flex().gap(2).children(p.topics.map((x, i) => h_flex().id(`pt-${i}`).gap(8).text_size(12)
        .child(div().flex_1().min_w(0).child(x.text))
        .child(div().text_size(11).text_color(t.dim).child(x.origin))
        .when(Boolean(x.carried), (el) => el.child(u.pill("carried")))))))
    // scan-allow-begin:dstask_state
    .child(sec("promises", p.promises.state !== "ok"
    // scan-allow-end:dstask_state
      ? u.note(`dstask ${p.promises.state}${p.promises.detail ? `: ${p.promises.detail}` : ""}`)
      : v_flex().gap(4)
        .child(h_flex().gap(8).items_start().child(div().w(70).flex_none().text_size(12).text_color(t.dim).child("I owe"))
          .child(div().flex_1().child(p.promises.owe.length ? taskList(u, "ow", p.promises.owe) : u.note("none"))))
        .child(h_flex().gap(8).items_start().child(div().w(70).flex_none().text_size(12).text_color(t.dim).child("they owe"))
          .child(div().flex_1().child(p.promises.owed.length ? taskList(u, "od", p.promises.owed) : u.note("none"))))))
    .when(p.last_decisions.lines.length > 0, (el) => el.child(sec(`last decisions · ${p.last_decisions.date}`,
      v_flex().gap(2).children(p.last_decisions.lines.map((l, i) => div().id(`ld-${i}`).text_size(12).child(l))))))
    .child(sec("meeting pages", m.meetings.length === 0 ? u.note("none yet")
      : div().flex().flex_row().flex_wrap().gap(6).children(m.meetings.map((x, i) =>
        h_flex().gap(5).items_center().px(7).py(2).rounded(5).bg(t.raised)
          .child(u.dot(u.tone(x.status)))
          .child(u.link(`mm-${i}`, `${x.date} · ${plain(x.status)}`, x.stem))))))
    .when(p.notes.length > 0, (el) => el.child(sec("notes", v_flex().gap(2)
      .children(p.notes.map((n, i) => u.note(n).id(`pn-${i}`))))));
}

export function open(r) {
  return {
    stem: r.series.stem,
    needs: ["brain.prep", "brain.meetings"],
    reads: [{ id: "prep", argv: ["meet", r.series.stem, "--prep", "--json"] },
            { id: "list", argv: ["meet", r.series.stem, "--list", "--json"] }],
    draw: drawPrep,
  };
}

export const needs = ["brain.series"];
export const layout = "half";
export const empty = "no series";
