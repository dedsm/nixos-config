// Hand-offs to the session (design v21 §3.4): judgment is never done by the app. A hand-off is a
// template of `brain ui` (`handoffs`) filled with the item's neutral fields (path, stem, the store)
// and typed into the session. Which buttons exist comes from the documents: an action with a
// `handoff`, or a page's `handoffs` list. This file is the one place that names a template key: the
// hand-offs the mod itself offers (the inbox's, which belongs to no item, the capture dialog's for the
// file it just wrote, and the session's own first message). Nothing here is a status, a kind or a path.
import { own } from "./ui.js";

// The inbox-wide hand-off: the Inbox header's button.
export const PROCESS = { key: "process_inbox", label: "Process the inbox" };
// The capture dialog's "Save & send to the session": the file it just wrote, as {path}.
export const FILE = { key: "file_entry", label: "File this capture" };
// The session's first message when it is made by "Open session" rather than by a hand-off.
// scan-allow-begin:handoff_key
export const OPEN_KEY = "open";
// scan-allow-end:handoff_key

const PLACEHOLDER = /\{(path|stem|title|store)\}/g;

// The template with its placeholders replaced, or {error} when the store has no such template or a
// placeholder had nothing to fill it (a half-filled message must never reach a terminal).
export function fillHandoff(ui, key, params) {
  const template = own(ui?.handoffs ?? {}, key);
  if (typeof template !== "string") return { text: null, error: `this store has no "${key}" hand-off` };
  const values = { store: ui?.store?.path ?? null, ...params };
  const missing = [];
  const text = template.replace(PLACEHOLDER, (m, name) => {
    const v = own(values, name);
    if (v === null || v === undefined || v === "") { missing.push(name); return m; }
    return String(v);
  });
  if (missing.length > 0) return { text: null, error: `the "${key}" hand-off needs ${missing.join(", ")}` };
  return { text, error: null };
}

// The hand-off an action carries (brain.day / page / inbox `actions[].handoff`): {key, params}.
export const ofAction = (action) => (action?.handoff ? { key: action.handoff.key, params: action.handoff.params ?? {} } : null);

// A page document's own hand-offs as popup entries: {label, handoff: {key, params}}. The params are
// the page's neutral fields; its title only goes along when the page is not sensitive.
export function ofPage(pageDoc) {
  const p = pageDoc?.page;
  if (!p) return [];
  const params = { path: p.path, stem: p.stem };
  if (p.sensitive !== true) params.title = p.title;
  const out = [];
  for (const h of pageDoc.handoffs ?? []) out.push({ key: `handoff-${h.key}`, label: h.label, mnemonic: null, argv: null, input: null, confirm: null, handoff: { key: h.key, params } });
  return out;
}
