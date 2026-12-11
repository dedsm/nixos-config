// A store module (brain.module/1): items of the store's own pages, shown as a calendar, a table, a
// list or a board. brain computes the order, the month grid, the columns and the groups; these
// renderers only place what they are given. An item opens its page's working view. Month navigation
// is a read brain hands over (`nav`), run by the view; nothing here does date arithmetic.
import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { pageSpec } from "./page.js";
import { own, rel } from "./ui.js";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function rows(doc) {
  const out = [];
  for (const it of doc.items) {
    out.push({ key: it.id, item: it, text: `${it.title} ${it.date ?? ""} ${it.group ?? ""}`, actions: it.actions ?? [],
      stem: it.page?.stem ?? null, ident: it.id ? { id: it.id, title: it.title } : null });
  }
  return out;
}

export function open(r) {
  return r.stem ? pageSpec(r.stem) : null;
}

const pick = (host, i) => (_e, cx) => host.selectRow(i, cx);

// Every renderer gets (host, u, doc, shown) where `shown` is the filtered row list; selection is
// the host's `at`, an index into `shown`.
function indexOfRow(shown, it) {
  for (let i = 0; i < shown.length; i++) if (shown[i].item === it) return i;
  return -1;
}

function errors(u, doc) {
  return v_flex().px(12).pt(6).gap(2).children(doc.errors.map((e, i) => div().id(`me-${i}`).text_size(12)
    // scan-allow-begin:tone_key
    .text_color(u.tone("overdue")).child(e.message ?? String(e))));
    // scan-allow-end:tone_key
}

function navBar(host, u, doc) {
  return h_flex().px(14).py(8).gap(8).items_center()
    .children(doc.nav.map((n, i) => u.btn(`nav-${i}`, `${n.label} (${n.mnemonic})`, (_e, cx) => host.navigate(n.argv, cx))))
    .child(div().text_size(15).font_semibold().pl(6).child(doc.range.month ?? ""));
}

// ---- calendar: the month grid brain computed, then the agenda --------------------------------
function agendaRows(host, u, doc, shown, withDay) {
  const t = u.t;
  const out = [];
  let last = null;
  shown.forEach((r, i) => {
    const it = r.item;
    if (it.date !== last) {
      last = it.date;
      if (withDay) out.push(div().id(`ah-${i}`).pt(8).pb(2).text_size(11).font_semibold().text_color(t.dim)
        .child(it.date ? `${it.date} · ${rel(it.days_until)}` : "no date"));
    }
    out.push(h_flex().id(`ag-${i}`).gap(8).px(8).py(4).rounded(6).items_start().cursor_pointer()
      .when(i === host.at, (el) => el.bg(t.selected)).hover((s) => s.bg(t.hover)).on_click(pick(host, i))
      .child(div().flex_1().min_w(0).text_size(12.5).child(it.title)));
  });
  return out;
}

function drawCalendar(host, u, doc, shown) {
  const t = u.t;
  const weeks = [];
  for (let i = 0; i < doc.cells.length; i += 7) weeks.push(doc.cells.slice(i, i + 7));
  const grid = v_flex().flex_1().min_w(0).gap(4)
    .child(h_flex().gap(4).children(WEEKDAYS.map((w) => div().flex_1().text_size(11).text_color(t.dim).px(6).child(w))))
    .children(weeks.map((wk, wi) => div().id(`wk-${wi}`).flex().flex_row().items_start().gap(4)
      .children(wk.map((c, ci) => {
        const here = [];
        // scan-allow-begin:calendar
        for (const it of doc.items) if (it.date === c.date) here.push(it);
        // scan-allow-end:calendar
        return v_flex().id(`c-${wi}-${ci}`).flex_1().min_w(0).h(86).p(5).gap(2).rounded(6).border_1()
          .border_color(c.today ? t.accent : t.border).bg(c.in_month ? t.surface : t.background)
          .child(div().text_size(11.5).font_semibold().text_color(c.today ? t.accent : c.in_month ? t.foreground : t.dim)
            .child(String(Number(c.date.slice(8)))))
          .children(here.map((it, k) => {
            const at = indexOfRow(shown, it);
            return div().id(`ce-${wi}-${ci}-${k}`).px(4).rounded(4).text_size(10.5).truncate().cursor_pointer()
              .bg(at === host.at ? t.accent : t.raised).text_color(at === host.at ? t.accent_foreground : t.foreground)
              .on_click(pick(host, at)).child(it.title);
          }));
      }))));
  return v_flex().size_full().min_h(0)
    .child(navBar(host, u, doc)).child(errors(u, doc))
    .child(div().flex().flex_row().items_start().flex_1().min_h(0).gap(12).px(14).pb(10)
      .child(grid)
      .child(v_flex().w(280).h_full().min_h(0).border_l_1().border_color(t.input).pl(10)
        .child(u.label("agenda"))
        .child(u.scroll("agenda", agendaRows(host, u, doc, shown, true)))));
}

// ---- list: the agenda alone, grouped by date --------------------------------------------------
function drawList(host, u, doc, shown) {
  return v_flex().size_full().min_h(0).child(errors(u, doc))
    .child(u.scroll("module-list", agendaRows(host, u, doc, shown, true), host.listScroll));
}

// ---- table: columns from brain, rows in brain's order ----------------------------------------
function drawTable(host, u, doc, shown) {
  const t = u.t;
  const head = h_flex().gap(8).px(8).py(4).border_b_1().border_color(t.input)
    .children(doc.columns.map((c, i) => div().id(`th-${i}`).flex_1().min_w(0).text_size(11).font_semibold().text_color(t.dim).child(c.label)));
  const body = shown.map((r, i) => h_flex().id(`tr-${i}`).gap(8).px(8).py(5).rounded(5).cursor_pointer()
    .when(i === host.at, (el) => el.bg(t.selected)).hover((s) => s.bg(t.hover)).on_click(pick(host, i))
    .children(doc.columns.map((c, k) => div().id(`td-${i}-${k}`).flex_1().min_w(0).truncate().text_size(12.5)
      .child(String(r.item.fields[c.key] ?? "")))));
  return v_flex().size_full().min_h(0).child(errors(u, doc)).child(head).child(u.scroll("module-table", body, host.listScroll));
}

// ---- board: one column per group brain lists, cards in brain's order -------------------------
function drawBoard(host, u, doc, shown) {
  const t = u.t;
  // brain's groups name every item's group (an item without one is in "none"): no column is invented here.
  const cards = (g) => {
    const out = [];
    shown.forEach((r, i) => {
      // scan-allow-begin:board
      if (r.item.group !== g.key) return;
      // scan-allow-end:board
      out.push(div().id(`bc-${i}`).p(8).rounded(6).border_1().cursor_pointer().text_size(12.5)
        .border_color(i === host.at ? t.accent : t.border).bg(i === host.at ? t.selected : t.raised)
        .on_click(pick(host, i)).child(r.item.title));
    });
    return out;
  };
  const col = (g) => v_flex().w(220).flex_none().h_full().min_h(0).gap(6).p(6).rounded(8).bg(t.surface)
    .child(div().text_size(12).font_semibold().text_color(t.dim).child(g.label))
    .child(u.scroll(`bd-${g.key}`, cards(g)));
  return v_flex().size_full().min_h(0).child(errors(u, doc))
    .child(div().flex().flex_row().gap(10).p(10).flex_1().min_h(0).children(doc.groups.map(col)));
}

export const DRAWERS = { calendar: drawCalendar, list: drawList, table: drawTable, board: drawBoard };

// The view's whole main pane, for every module view type; a type this mod does not know (a newer
// store) says so instead of guessing.
export function main(host, u, doc, shown) {
  const draw = own(DRAWERS, doc.view);
  if (!draw) return u.panel("this view type needs a newer brain space", [`module view: ${doc.view}`, "rebuild (darwin-rebuild / nixos-rebuild switch)"]);
  return draw(host, u, doc, shown);
}

export const needs = ["brain.module"];
export const layout = "half";
export const reveal = false;
export const empty = "nothing in this module";
export const navigation = (doc) => doc.nav;
