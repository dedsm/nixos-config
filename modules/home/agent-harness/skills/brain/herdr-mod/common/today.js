// Today: brain.day/1. The pick (brain's ranked "what next"), then each section that has items, then
// the tokens with their remedies. Headings come from the section keys in the document, in its order;
// an empty section draws nothing (design §1.5). Selecting an item opens its page's working view,
// or, for a task (which is not a page), what brain knows of it.
import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { drawFacts, pageSpec, factRow } from "./page.js";
import { nameOf, plain, rel, words } from "./ui.js";

function meta(i) {
  const bits = [];
  if (i.date) bits.push(i.days_until == null ? i.date : `${i.date} · ${rel(i.days_until)}`);
  if (i.people?.length) bits.push(i.people.join(", "));
  if (i.age_days != null) bits.push(`${i.age_days}d old`);
  // scan-allow-begin:label
  if (i.quiet_days != null && i.quiet_threshold != null) bits.push(`quiet ${i.quiet_days}d of ${i.quiet_threshold}d`);
  // scan-allow-end:label
  return bits.join(" · ");
}

function itemRow(key, item, text, extra) {
  return { key, item, text: `${item.title} ${text}`, actions: item.actions ?? [], stem: item.stem ?? item.series?.stem ?? null,
    ident: item.id ? { id: item.id, title: item.title } : null, ...extra };
}

export function rows(doc) {
  const out = [];
  if (doc.pick.length > 0) out.push({ key: "h-pick", heading: "Pick", text: "", static: true });
  for (const p of doc.pick) out.push(itemRow(`pick-${p.rank}`, p.item, p.reason, { reason: p.reason }));
  for (const [name, list] of Object.entries(doc.sections)) {
    if (list.length === 0) continue;
    out.push({ key: `h-${name}`, heading: words(name), text: "", static: true });
    list.forEach((item, n) => out.push(itemRow(`${name}-${n}`, item, name, {})));
  }
  if (doc.tokens.length > 0) out.push({ key: "h-tokens", heading: "Tokens", text: "", static: true });
  doc.tokens.forEach((k, n) => out.push({ key: `tok-${n}`, token: k, text: `${k.key} ${k.detail}`, static: true }));
  return out;
}

export function row(r, sel, u) {
  const t = u.t;
  if (r.heading) return u.heading(r.heading);
  if (r.token) {
    const k = r.token;
    return h_flex().gap(10).px(8).py(4).items_start()
      .child(u.pill(`${plain(k.key)} ${k.count}`, u.tone(k.class)))
      .child(v_flex().flex_1().min_w(0)
        .child(div().text_size(12).child(k.detail))
        .child(div().text_size(11.5).text_color(t.accent).child(`remedy: ${k.remedy}`)));
  }
  const i = r.item;
  return h_flex().gap(8).px(8).py(5).rounded(6).items_start()
    .when(sel, (el) => el.bg(t.selected))
    .when(r.reason !== undefined, (el) => el.child(div().w(84).flex_none().text_size(10.5).pt(2)
      .text_color(u.tone(r.reason)).child(plain(r.reason))))
    .child(v_flex().flex_1().min_w(0).gap(1)
      .child(h_flex().gap(6).items_center().child(div().text_size(12.5).truncate().child(i.title))
        .when(Boolean(i.sensitive), (el) => el.child(u.pill("sensitive", t.dim)))
        .children(i.flags.map((f, n) => u.pill(plain(f), u.tone(f)).id(`fl-${n}`))))
      .child(div().text_size(11).text_color(t.dim).truncate().child(meta(i)))
      .when(Boolean(i.next), (el) => el.child(div().text_size(11.5).text_color(t.muted).truncate().child(`→ ${i.next}`))));
}

export const top = (doc, u) => div().px(12).pt(8).pb(2).text_size(12).text_color(u.t.muted)
  .child(`${doc.date} · ${doc.summary.balance?.line ?? ""}`);

export const headline = (doc) => doc.summary.line;

function drawTask(host, u, _docs, spec) {
  const t = u.t;
  const i = spec.local;
  const tk = i.task ?? {};
  // brain's context (brain.day/1 `context`): the pages that mention the task, its project page and
  // when it was created; dstask itself holds only the summary and tags.
  const cx = i.context ?? { project: null, sources: [], created: null };
  const pairs = [["state", i.status ?? "—"], ["created", cx.created ?? "—"],
    ["age", i.age_days == null ? "—" : `${i.age_days}d`], ["tags", (tk.tags ?? []).join(" ") || "—"]];
  if (tk.project && !cx.project) pairs.push(["dstask project", tk.project]);
  if (tk.priority) pairs.push(["priority", tk.priority]);
  pairs.push(["id", `${tk.id ?? "?"} · ${tk.uuid ?? i.id}`]);
  const extra = v_flex().gap(8)
    .when(cx.sources.length > 0, (el) => el.child(factRow(u, "from", v_flex().gap(6)
      .children(cx.sources.map((s, n) => v_flex().gap(1)
        .child(h_flex().gap(6).items_center()
          .child(u.link(`ts-${n}`, nameOf(s.page), s.page.stem))
          .when(Boolean(s.date), (el2) => el2.child(div().text_size(11).text_color(t.dim).child(s.date ?? ""))))
        .when(Boolean(s.line), (el2) => el2.child(div().text_size(11.5).text_color(t.muted).child(s.line ?? ""))))))))
    .when(cx.sources.length === 0, (el) => el.child(factRow(u, "from",
      div().text_size(11.5).text_color(t.dim).child("no page mentions this task yet"))))
    .when(Boolean(cx.project), (el) => el.child(factRow(u, "part of", u.link("tproj", nameOf(cx.project ?? {}), cx.project?.stem))))
    .when(i.people.length > 0, (el) => el.child(factRow(u, "with",
      div().flex().flex_row().flex_wrap().gap(8).children(i.people.map((p, n) => u.link(`tp-${n}`, p, p))))));
  return drawFacts(host, u, i.title, i.flags.map((f, n) => u.pill(plain(f), u.tone(f)).id(`tf-${n}`)), pairs, extra);
}

export function open(r) {
  if (r.stem) return pageSpec(r.stem);
  return { stem: null, needs: [], reads: [], local: r.item, draw: drawTask };
}

export const needs = ["brain.day"];
export const layout = "half";
export const empty = "nothing pending";
