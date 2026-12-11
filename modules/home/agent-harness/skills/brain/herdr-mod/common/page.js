// A page's working view: brain.page/1 says which blocks apply and in what order (`blocks`); this
// draws exactly those, with their content already worded by brain (`facts`), and then the page body
// (`segments`), whose wikilinks brain has already turned into brain:<stem> links.
import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { actionBar } from "./actions.js";
import { nameOf, own, plain, rel, words } from "./ui.js";

const KEY_W = 82;

const chips = (u, id, pages, extra) => div().flex().flex_row().flex_wrap().gap(8).items_center()
  .children(pages.map((p, i) => h_flex().gap(5).items_center()
    .child(u.link(`${id}-${i}`, nameOf(p), p.stem))
    .when(Boolean(extra?.(p)), (el) => el.child(div().text_size(11).text_color(u.t.dim).child(extra(p))))));

const row = (u, label, body) => h_flex().gap(8).items_start().text_size(12)
  .child(div().w(KEY_W).flex_none().text_color(u.t.dim).child(label))
  .child(div().flex_1().min_w(0).child(body));

// ---- the blocks of brain.page/1, by name ------------------------------------------------------
function facts(u, d) {
  return v_flex().gap(3).children(d.facts.map((f, i) => row(u, f.label, div().id(`fact-${i}`).child(f.value))));
}
function chain(u, d) {
  const out = [];
  d.chain.forEach((p, i) => {
    out.push(u.link(`ch-${i}`, nameOf(p), p.stem));
    out.push(div().id(`chs-${i}`).text_color(u.t.dim).child("›"));
  });
  out.push(div().text_color(u.t.muted).child(nameOf(d.page)));
  return h_flex().gap(6).text_size(11.5).flex_wrap().children(out);
}
function children(u, d, name) {
  return row(u, plain(name), chips(u, "kid", d.children, (p) => p.status));
}
function backlinks(u, d, name) {
  return row(u, plain(name), chips(u, "bl", d.backlinks));
}
function milestones(u, d, name) {
  const m = d.milestones;
  return row(u, `${plain(name)} ${m.done}/${m.total}`, v_flex().gap(2).children(m.items.map((it, i) =>
    h_flex().id(`ms-${i}`).gap(8).text_size(12)
      .child(div().w(14).flex_none().text_color(it.done ? u.t.done : u.t.dim).child(it.done ? "☑" : "☐"))
      .child(div().w(78).flex_none().text_color(u.t.dim).child(it.date ?? ""))
      .child(div().flex_1().min_w(0).text_color(it.done ? u.t.muted : u.t.foreground).child(it.text))
      .child(div().text_size(11).text_color(u.t.dim).flex_none().child(it.done ? "" : rel(it.days_until))))));
}
function topics(u, d, name) {
  return row(u, plain(name), v_flex().gap(2).children(d.topics.map((it, i) =>
    h_flex().id(`tp-${i}`).gap(8).text_size(12)
      // scan-allow-begin:topic_state
      .child(div().w(14).flex_none().text_color(u.t.dim).child(it.state === "open" ? "☐" : "☑"))
      // scan-allow-end:topic_state
      // scan-allow-begin:topic_state
      .child(div().flex_1().min_w(0).text_color(it.state === "struck" ? u.t.dim : u.t.foreground).child(it.text))
      // scan-allow-end:topic_state
      .when(Boolean(it.carried), (el) => el.child(u.pill("carried"))))));
}
function series(u, d, name) {
  const s = d.series;
  return row(u, plain(name), v_flex().gap(3)
    .child(h_flex().gap(8).flex_wrap().items_center()
      .child(u.link("sr-page", nameOf(s), s.stem))
      .child(u.pill(s.cadence_label ?? s.cadence ?? ""))
      .child(u.pill(`last ${s.last ?? "—"}`))
      // scan-allow-begin:tone_key
      .child(u.pill(`next ${s.next_label ?? s.next ?? "—"}`, s.overdue ? u.tone("overdue") : null)))
      // scan-allow-end:tone_key
    .child(div().text_size(11.5).text_color(u.t.dim).child(`${s.open_topics} open topics · I owe ${s.owe} · they owe ${s.owed}`)));
}
function meetings(u, d, name) {
  return row(u, plain(name), div().flex().flex_row().flex_wrap().gap(6).children(d.meetings.map((m, i) =>
    h_flex().gap(5).items_center().px(7).py(2).rounded(5).bg(u.t.raised)
      .child(u.dot(u.tone(m.status)))
      .child(u.link(`mt-${i}`, `${m.date} · ${m.status}`, m.stem)))));
}
function taskLine(u, k, task) {
  return h_flex().id(`${k}`).gap(8).text_size(12)
    .child(div().flex_1().min_w(0).child(task.summary))
    .when(Boolean(task.due), (el) => el.child(div().text_size(11).text_color(u.t.dim).child(task.due)));
}
function tasks(u, d, name) {
  const t = d.tasks;
  // scan-allow-begin:dstask_state
  if (t.state !== "ok") return row(u, plain(name), u.note(`dstask ${t.state}${t.detail ? `: ${t.detail}` : ""}`));
  // scan-allow-end:dstask_state
  const out = [];
  for (const [label, list] of [["I owe", t.owe], ["they owe", t.owed], ["other", t.other]]) {
    list.forEach((k, i) => out.push(row(u, i === 0 ? label : "", taskLine(u, `tk-${label}-${i}`, k))));
  }
  return v_flex().gap(2).children(out);
}
function evidence(u, d, name) {
  return row(u, plain(name), v_flex().gap(2).children(d.evidence.lines.map((l, i) =>
    h_flex().id(`ev-${i}`).gap(8).text_size(12)
      .child(div().w(78).flex_none().text_color(u.t.dim).child(l.date))
      .child(div().flex_1().min_w(0).child(l.text)))));
}

// The drawers by the block names brain lists.
const BLOCKS = { facts, chain, children, milestones, topics, series, meetings, tasks, evidence, backlinks };

const markdown = (d) => {
  const parts = [];
  for (const s of d.segments) if (s.type === "markdown") parts.push(s.text);
  return parts.join("\n");
};

export function drawPage(host, u, docs) {
  const d = docs.page;
  const t = u.t;
  const p = d.page;
  if (!p) return u.panel("no page", [d.store?.remedy ?? "brain returned no page"], t.muted);
  const drawn = [];
  d.blocks.forEach((name, i) => {
    const draw = own(BLOCKS, name);
    if (draw) drawn.push(draw(u, d, name).id(`blk-${i}`));
  });
  const body = markdown(d);
  const buttons = actionBar(host, u, "pa", host.itemsFor(d));
  return v_flex().size_full().min_h(0)
    .child(v_flex().gap(6).px(16).pt(12).pb(10).border_b_1().border_color(t.input).max_h(300).overflow_y_scroll()
      .child(div().text_size(17).font_semibold().child(nameOf(p)))
      .child(h_flex().gap(6).flex_wrap()
        .when(Boolean(p.kind), (el) => el.child(u.pill(p.kind)))
        .when(Boolean(p.status), (el) => el.child(u.pill(p.status, u.tone(p.status))))
        .when(Boolean(p.attention), (el) => el.child(u.pill(p.attention, u.tone(p.attention))))
        .when(Boolean(p.sensitive), (el) => el.child(u.pill("sensitive", t.dim)))
        .when(Boolean(p.dirty), (el) => el.child(u.pill("uncommitted", t.ansi3)))
        // scan-allow-begin:label
        .when(p.quiet?.over === true, (el) => el.child(u.pill(`quiet ${p.quiet.days}d`, t.blocked)))
        // scan-allow-end:label
        .children(p.tags.map((g, i) => div().id(`tag-${i}`).text_size(11).text_color(t.dim).child(`#${g}`))))
      .when(buttons !== null, (el) => el.child(buttons))
      .children(drawn))
    .child(div().flex_1().min_h(0).px(18).py(10).text_size(13)
      .child(u.md(`pg-${p.stem}`, body || "_empty_")));
}

// The detail spec of a page: what to read, what it needs, how to draw it.
export const pageSpec = (stem) => ({
  stem,
  page: true,
  needs: ["brain.page"],
  reads: [{ id: "page", argv: ["page", stem, "--json"] }],
  draw: drawPage,
});

// A fact list for things that are not pages (a task, an inbox entry): label/value pairs.
export function drawFacts(host, u, title, pills, pairs, extra) {
  const t = u.t;
  return v_flex().size_full().min_h(0).p(16).gap(8)
    .child(div().text_size(17).font_semibold().child(title))
    .child(h_flex().gap(6).flex_wrap().children(pills))
    .children(pairs.map(([k, v], i) => row(u, words(k), div().id(`kv-${i}`).child(v))))
    .when(Boolean(extra), (el) => el.child(extra))
    .child(div().h(1).bg(t.input));
}
export { row as factRow, chips };
