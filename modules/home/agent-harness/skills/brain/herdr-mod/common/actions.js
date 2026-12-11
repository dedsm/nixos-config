// What a view offers for an item: the `actions` its document carries (brain computed them from the same
// state that produced the item: a done page has no Done, a store without series no Start meeting) and,
// for a page, the page document's `handoffs`. These helpers only gather and draw them; running one is
// the view's (a hand-off) or the dialog's (a write, flow.js).
import { div } from "gpui-kit";
import { h_flex } from "gpui-base";
import { ofPage } from "./handoffs.js";
import { nameOf } from "./ui.js";

// The slice of brain.ui a popup or dialog needs, as plain JSON (no title, nothing persisted).
export const flowUi = (ui) => ({ store: { path: ui?.store?.path ?? null }, session: ui?.session ?? null, handoffs: ui?.handoffs ?? {} });

// The actions of a selected item: its own list, else the loaded page document's (a Browse row has
// none of its own), then the page's hand-offs.
export function itemActions(row, pageDoc) {
  const own = row?.actions ?? [];
  const list = own.length > 0 ? own : (pageDoc?.actions ?? []);
  return [...list, ...ofPage(pageDoc)];
}

// The one target of every key, button, popup and dialog that acts on an item. `row` is the selected
// row (or null); `shown` is what the detail panel shows, {stem, page, doc}: the stem it is about (or
// null), whether it is a page's working view, and that page's loaded document. When the panel shows a
// page other than the row's (a followed link, or a j/k since the last open) the target is that page,
// with the items the panel draws for it: the buttons on screen are what a mnemonic runs. Otherwise it
// is the row (a detail that is not a page, such as a review's, draws the row's own actions). The stem
// is the panel's when it has one: what `e` edits and `c` captures about. `ident` is the item `c`
// captures on, {id, title}, or null: the row's own (rows that have an id carry one: a task, a
// milestone, a page of a module) or, for a followed page, the page's path once it has loaded.
// {stem, items, ident}.
export function targetOf(row, shown) {
  const stem = shown?.stem ?? null;
  if (shown?.page === true && stem && (!row || row.stem !== stem)) {
    const p = shown.doc?.page;
    return { stem, items: itemActions(null, shown.doc ?? null), ident: p?.path ? { id: p.path, title: nameOf(p) } : null };
  }
  if (!row) return { stem, items: [], ident: null };
  return { stem: stem ?? row.stem ?? null, items: itemActions(row, shown?.page === true ? shown.doc ?? null : null), ident: row.ident ?? null };
}

// The hand-offs among them, and the mnemonic table of the writes.
export function handoffsOf(items) {
  const out = [];
  for (const a of items) if (a.handoff) out.push(a);
  return out;
}

// "d done · t status": what the footer says the keys do on the selected item.
export function mnemonicHint(items) {
  const bits = [];
  for (const a of items) if (a.mnemonic) bits.push(`${a.mnemonic} ${a.label}`);
  return bits.join(" · ");
}

// A row of buttons for a detail panel: `primary` actions first (brain marks the one-click action), each
// labelled with its mnemonic. `run(item, shift, cx)` is the host's.
export function actionBar(host, u, id, items) {
  if (items.length === 0) return null;
  const first = [];
  const rest = [];
  for (const a of items) (a.primary === true ? first : rest).push(a);
  return h_flex().gap(6).flex_wrap().items_center()
    .child(div().text_size(10.5).text_color(u.t.dim).child("ACTIONS"))
    .children([...first, ...rest].map((a, i) => u.btn(`${id}-${i}`, a.mnemonic ? `${a.label} (${a.mnemonic})` : a.label,
      (e, cx) => host.runItem(a, e?.modifiers?.shift === true, cx), a.primary === true)));
}
