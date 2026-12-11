// Today: brain.day/1. The pick (brain's ranked "what next"), then each section that has items, then
// the tokens with their remedies. Headings come from the section keys in the document, in its order;
// an empty section draws nothing (design §1.5). Selecting an item opens its page's working view,
// or, for a task (which is not a page), what brain knows of it.
import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { drawFacts, pageSpec, factRow } from "./page.js";
import { plain, rel, words } from "./ui.js";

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
  const i = spec.local;
  const tk = i.task ?? {};
  const pairs = [["state", i.status ?? "—"], ["age", i.age_days == null ? "—" : `${i.age_days}d`],
    ["id", `${tk.id ?? "?"} · ${tk.uuid ?? i.id}`], ["tags", (tk.tags ?? []).join(" ") || "—"]];
  if (tk.project) pairs.push(["dstask project", tk.project]);
  if (tk.priority) pairs.push(["priority", tk.priority]);
  return drawFacts(host, u, i.title, i.flags.map((f, n) => u.pill(plain(f), u.tone(f)).id(`tf-${n}`)), pairs,
    i.people.length > 0
      ? factRow(u, "with", div().flex().flex_row().flex_wrap().gap(8).children(i.people.map((p, n) => u.link(`tp-${n}`, p, p))))
      : null);
}

export function open(r) {
  if (r.stem) return pageSpec(r.stem);
  return { stem: null, needs: [], reads: [], local: r.item, draw: drawTask };
}

export const needs = ["brain.day"];
export const layout = "half";
export const empty = "nothing pending";
