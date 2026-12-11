// The only readers and writers of shared(): the keys of design v21 §8.3, and ids only.
// herdr persists shared state in plaintext, so nothing here ever holds a title, an entry's text or a
// task's summary; a value of the wrong shape is refused rather than stored.
import { shared, setShared } from "herdr";

const isId = (v) => typeof v === "string" && v.length > 0;

export function getSpace() {
  const v = shared("brain.space");
  return isId(v) ? v : null;
}
export function putSpace(id) {
  if (id !== null && !isId(id)) throw new Error("brain.space holds a space id");
  setShared("brain.space", id);
}

// view id -> tab id
export function getTabs() {
  const v = shared("brain.tabs");
  const out = {};
  if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) if (isId(x)) out[k] = x;
  return out;
}
export function putTabs(map) {
  const out = {};
  for (const [k, x] of Object.entries(map)) {
    if (!isId(x)) throw new Error("brain.tabs holds view id -> tab id");
    out[k] = x;
  }
  setShared("brain.tabs", out);
}

// the stem of the focused item, or null
export function getFocus() {
  const v = shared("brain.focus");
  return isId(v) ? v : null;
}
export function putFocus(stem) {
  if (stem !== null && !isId(stem)) throw new Error("brain.focus holds a stem");
  setShared("brain.focus", stem);
}

// The item the focused row is (an item id, as brain.day / brain.module give it) and the view it was
// selected in (a view id), each or null: what the capture dialog opened from a key or the palette
// records as `--item` and `--from`. Ids only, like the stem above.
export function getFocusItem() {
  const v = shared("brain.focus.item");
  if (!v || typeof v !== "object") return { item: null, view: null };
  return { item: isId(v.item) ? v.item : null, view: isId(v.view) ? v.view : null };
}
export function putFocusItem(f) {
  if (f !== null && ((f.item !== null && !isId(f.item)) || (f.view !== null && !isId(f.view)))) {
    throw new Error("brain.focus.item holds an item id and a view id");
  }
  setShared("brain.focus.item", f === null ? null : { item: f.item, view: f.view });
}

// A wall-clock stamp (epoch ms) for the entries of shared() that expire: when a capture was made, when
// a copy started making the session. Never a store date.
export const clock = () => {
  // scan-allow-begin:clock
  return Date.now();
  // scan-allow-end:clock
};

// This machine's captures of the last ten minutes (design §4.3), newest first, at most five, as
// [entry id, epoch ms] pairs: the undo dialog asks brain for those entries' text, and an id brain no
// longer lists drops out by itself. An older one is dropped here, so a toast from hours ago cannot
// offer a capture long since filed.
const RECENT_MAX = 5;
const RECENT_MS = 10 * 60 * 1000;
function recentPairs() {
  const v = shared("brain.recent");
  const out = [];
  const now = clock();
  if (Array.isArray(v)) {
    for (const x of v) {
      if (Array.isArray(x) && isId(x[0]) && Number.isFinite(x[1]) && now - x[1] < RECENT_MS) out.push([x[0], x[1]]);
    }
  }
  return out;
}
export function getRecent() {
  const out = [];
  for (const [id] of recentPairs()) out.push(id);
  return out;
}
function putRecent(pairs) {
  setShared("brain.recent", pairs.slice(0, RECENT_MAX));
}
const without = (id) => {
  const out = [];
  for (const x of recentPairs()) if (x[0] !== id) out.push(x);
  return out;
};
export const addRecent = (id) => putRecent([[id, clock()], ...without(id)]);
export const dropRecent = (id) => putRecent(without(id));

// The tabs the mod started (edit, unlock) and must close once their program is done, as [tab id, epoch
// ms it was started] pairs (ids and a clock, nothing else). It is shared because the copy that starts
// a tab may be an overlay that closes within a second, taking its tasks with it: every long-lived
// copy of the brain mod watches these. The stamp tells a program that has not started from one that
// ended before anybody looked (session.js, closePlan).
function watchPairs() {
  const v = shared("brain.watch");
  const out = [];
  if (Array.isArray(v)) for (const x of v) if (Array.isArray(x) && isId(x[0]) && Number.isFinite(x[1]) && !out.some((o) => o[0] === x[0])) out.push([x[0], x[1]]);
  return out;
}
export const getWatch = () => watchPairs().map(([id, since]) => ({ id, since }));
export function addWatch(id) {
  if (!isId(id)) throw new Error("brain.watch holds tab ids");
  const pairs = watchPairs();
  if (!pairs.some((p) => p[0] === id)) setShared("brain.watch", [...pairs, [id, clock()]]);
}
export function dropWatch(id) {
  const pairs = watchPairs();
  if (!pairs.some((p) => p[0] === id)) return;
  const out = [];
  for (const p of pairs) if (p[0] !== id) out.push(p);
  setShared("brain.watch", out);
}

// {store, since}: a session tab is being made (a path and epoch ms), so another copy that wants the
// session waits for its label instead of making a second one.
export function getPending() {
  const v = shared("brain.session.pending");
  return v && typeof v === "object" && isId(v.store) && Number.isFinite(v.since) ? { store: v.store, since: v.since } : null;
}
export function putPending(p) {
  if (p !== null && !(isId(p.store) && Number.isFinite(p.since))) throw new Error("brain.session.pending holds a store path and epoch ms");
  setShared("brain.session.pending", p);
}

// {overlay, terminal}: the session strip ctrl-shift-s opened (an overlay id and the terminal it shows),
// so the next press can tell the strip is up and close it (session.js, stripPlan).
export function getStrip() {
  const v = shared("brain.strip");
  return v && typeof v === "object" && isId(v.overlay) && isId(v.terminal) ? { overlay: v.overlay, terminal: v.terminal } : null;
}
export function putStrip(s) {
  if (s !== null && !(isId(s.overlay) && isId(s.terminal))) throw new Error("brain.strip holds an overlay id and a terminal id");
  setShared("brain.strip", s);
}
