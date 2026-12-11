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
