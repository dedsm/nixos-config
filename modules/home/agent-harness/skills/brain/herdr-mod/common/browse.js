// Browse and People: brain.pages/1, every page in brain's order (grouped as `groups`), People being
// the same document filtered by brain. Selecting a page opens its working view.
import { div } from "gpui-kit";
import { h_flex } from "gpui-base";
import { pageSpec } from "./page.js";
import { nameOf, words } from "./ui.js";

export function rows(doc) {
  const out = [];
  let group = null;
  for (const p of doc.pages) {
    if (p.group !== group) {
      group = p.group;
      out.push({ key: `h-${group}`, heading: words(group), text: "", static: true });
    }
    out.push({ key: p.path, page: p, text: `${nameOf(p)} ${p.stem} ${p.tags.join(" ")}`, actions: [], stem: p.stem });
  }
  return out;
}

export function row(r, sel, u) {
  if (r.heading) return u.heading(r.heading);
  const t = u.t, p = r.page;
  return h_flex().gap(7).px(8).py(3).rounded(5).items_center()
    .when(sel, (el) => el.bg(t.selected))
    .child(u.dot(p.status ? u.tone(p.status) : t.background))
    .child(div().flex_1().min_w(0).truncate().text_size(12.5)
      .text_color(p.unreadable ? t.dim : t.foreground).child(p.unreadable ? p.stem : nameOf(p)))
    .when(p.dirty === true, (el) => el.child(div().w(6).h(6).flex_none().rounded_full().bg(t.ansi3)));
}

export const open = (r) => (r.stem ? pageSpec(r.stem) : null);
export const needs = ["brain.pages"];
export const layout = "narrow";
export const empty = "no pages";
