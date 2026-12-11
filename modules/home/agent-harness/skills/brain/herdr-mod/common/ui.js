// The look: small builders over gpui-kit that every view shares. Wording helpers only; nothing here
// decides what to show (brain does), it only draws what it is given.
import { div } from "gpui-kit";
import { v_flex, h_flex, TextView } from "gpui-base";
import { theme } from "herdr";
import { openUrl } from "./data.js";

// "in_flight" -> "in flight", and with a capital for a heading.
export const plain = (s) => String(s ?? "").replace(/[_-]+/g, " ");
export const words = (s) => {
  const t = plain(s);
  return t.charAt(0).toUpperCase() + t.slice(1);
};
// brain's days_until as words: 0 today, 3 "in 3d", -2 "2d late".
// scan-allow-begin:rel
export const rel = (n) => (n == null ? "" : n === 0 ? "today" : n > 0 ? `in ${n}d` : `${Math.abs(n)}d late`);
// scan-allow-end:rel
// o[k] only when o has k itself: a document's own words ("constructor") never reach a prototype.
export const own = (o, k) => (Object.prototype.hasOwnProperty.call(o, k) ? o[k] : undefined);
// The title to show for something that may have none (an unreadable page, an index file).
export const nameOf = (p) => p?.title ?? p?.stem ?? "";

// The display filter: rows whose text contains the query, in brain's order. Headings (no text of
// their own) go while a query is typed.
export function narrow(rows, query) {
  const q = String(query ?? "").trim().toLowerCase();
  if (!q) return rows;
  const out = [];
  for (const r of rows) if (!r.heading && r.text.toLowerCase().includes(q)) out.push(r);
  return out;
}

// The helpers a view draws with. `host` is the view: it owns the link registry, the page opener and
// the list's scroll handle.
export function kit(host) {
  const t = theme();
  // scan-allow-begin:tone
  const TONES = {
    overdue: t.blocked, owed_alert: t.blocked, meeting_today: t.accent, due_soon: t.working,
    due_lead: t.working, owed: t.ansi3, focus: t.done, quiet: t.dim, over_threshold: t.blocked,
    over_limit: t.ansi3, orphaned: t.dim, active: t.working, blocked: t.blocked, done: t.done,
    planned: t.accent, idea: t.dim, archived: t.dim, workload: t.working, held: t.done,
  };
  // scan-allow-end:tone
  const tone = (v) => own(TONES, v) ?? t.muted;
  const u = {
    t,
    tone,
    btn: (id, label, action, primary) => h_flex().id(id).h(26).px(10).items_center().rounded(7).border_1()
      .border_color(primary ? t.solid : t.input).bg(primary ? t.solid : t.raised).flex_none()
      .text_color(primary ? t.solid_foreground : t.foreground).text_size(12).cursor_pointer()
      .hover((s) => s.opacity(0.85)).on_click(action).child(label),
    pill: (text, color) => div().px(6).py(1).rounded(5).border_1().border_color(color ?? t.input)
      .text_color(color ?? t.muted).text_size(11).flex_none().child(String(text)),
    dot: (color) => div().w(7).h(7).flex_none().rounded_full().bg(color ?? t.dim),
    // A link to a page, by stem. Registered in render order so the keyboard can walk the links
    // (tab moves into the detail, j/k between its links, enter opens).
    link: (id, label, stem) => {
      const n = host.links.length;
      host.links.push(stem);
      const hot = host.area === "detail" && host.linkAt === n;
      return div().id(id).text_color(t.accent).cursor_pointer().hover((s) => s.opacity(0.8))
        .when(hot, (el) => el.bg(t.selected).rounded(4))
        .on_click((_e, cx) => host.openPage(stem, cx)).child(label);
    },
    card: (id) => v_flex().id(id).p(10).gap(4).rounded(8).border_1().border_color(t.border).bg(t.surface),
    label: (text) => div().text_size(10.5).text_color(t.dim).child(String(text).toUpperCase()),
    heading: (text) => div().px(8).pt(10).pb(2).text_size(11).font_semibold().text_color(t.dim).child(String(text)),
    note: (text, color) => div().text_size(12).text_color(color ?? t.dim).child(String(text)),
    scroll: (id, children, handle) => div().flex_1().min_h(0).relative()
      .child(v_flex().id(id).absolute().inset_0().overflow_y_scroll()
        .when(Boolean(handle), (el) => el.track_scroll(handle)).children(children)),
    // Markdown from brain, wikilinks already rewritten to brain:<stem>.
    md: (id, text) => TextView.markdown(id, text).size_full().scrollable(true).selectable(true)
      .on_link_click((url, cx) => {
        if (url.startsWith("brain:")) host.openPage(url.slice(6), cx);
        else openUrl(url);
      }),
    // `buttons`: [[id, label, action, primary], ...] under the text (the locked panel's Unlock).
    panel: (title, lines, color, buttons) => v_flex().size_full().items_center().justify_center().p(24).gap(8)
      .child(div().text_size(15).font_semibold().text_color(color ?? t.foreground).child(title))
      .children(lines.map((l, i) => div().id(`pn-${i}`).text_size(12.5).text_color(t.muted).child(l)))
      .when(Boolean(buttons?.length), (el) => el.child(h_flex().gap(8).pt(6)
        .children(buttons.map(([id, label, act, primary]) => u.btn(id, label, act, primary))))),
    banner: (id, text, color) => div().id(id).px(12).py(6).text_size(12).text_color(color ?? t.foreground)
      .border_b_1().border_color(color ?? t.input).child(text),
  };
  return u;
}
