// What the opener and the shown copy do about tabs, as data. Pure: no herdr call, so the plans are
// snapshot-tested (tests/ui). The rule of design v21 §2.2: add the tab a view lacks, never close one
// by itself; a tab whose view is gone is only offered for closing.

import { MAJORS, parseSchema } from "./data.js";

// ui: brain.ui/1; tabs: view id -> tab id (shared "brain.tabs"); live: the tab ids that exist now.
export function planTabs(ui, tabs, live) {
  // A brain.ui of another major may mean something else by `views`: plan nothing from it (design §6.4).
  const schema = parseSchema(ui?.schema);
  if (!schema || schema.name !== "brain.ui" || schema.major !== MAJORS["brain.ui"]) {
    return { create: [], keep: [], stale: [], close: [] };
  }
  const create = [];
  const keep = [];
  const stale = [];
  const listed = {};
  for (const v of ui?.views ?? []) {
    listed[v.id] = true;
    if (tabs[v.id] && live.includes(tabs[v.id])) keep.push(v.id);
    else create.push({ id: v.id, mod: v.mod ?? "brain", name: v.tab_name, props: v.props });
  }
  // A partial list (locked store, no store) says nothing about views it cannot detect: an absent
  // view is not a gone one, so nothing is offered for closing.
  if (ui?.views_state === "complete") {
    for (const id of Object.keys(tabs)) if (!listed[id] && live.includes(tabs[id])) stale.push(id);
  }
  return { create, keep, stale, close: [] };
}

// The plan as text lines (the snapshot form).
export function planLines(plan) {
  const lines = [];
  for (const c of plan.create) lines.push(`create ${c.id}: mod ${c.mod}, tab "${c.name}", props ${JSON.stringify(c.props)}`);
  for (const id of plan.keep) lines.push(`keep ${id}`);
  for (const id of plan.stale) lines.push(`offer to close ${id}`);
  lines.push(`close: ${plan.close.length === 0 ? "nothing" : plan.close.join(", ")}`);
  return lines;
}
