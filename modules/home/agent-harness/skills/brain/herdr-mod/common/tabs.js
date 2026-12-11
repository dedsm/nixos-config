// The structural side of the space: finding it, its tabs and the shown copy, and adding a tab. These
// are the only herdr calls that change what the person sees, and only the opener and the shown copy
// make them (design v21 §2.2); what to do comes from plan.js. Ids are found by comparing spaces()
// before and after, because run() returns null.
import { run, spaces, panes, terminals } from "herdr";
import { getSpace, getTabs, putTabs } from "./state.js";
import { planTabs } from "./plan.js";

export function allTabIds() {
  const out = [];
  for (const s of spaces()) for (const t of s.tabs) out.push(t.id);
  return out;
}

export function liveTabIds(spaceId) {
  const out = [];
  for (const s of spaces()) if (s.id === spaceId) for (const t of s.tabs) out.push(t.id);
  return out;
}

// Is the tab of this view the one shown now? Only that copy reconciles: at most one per window.
export function isShown(viewId) {
  const tab = getTabs()[viewId];
  if (!tab) return false;
  for (const s of spaces()) if (s.active) for (const t of s.tabs) if (t.id === tab && t.active) return true;
  return false;
}

// The name the space is made with.
export const SPACE_NAME = "brain";

// Is this space the brain's own: named "brain" by someone (a space nobody named takes its name from
// where its first terminal is, so a terminal in a folder called brain does not make it ours), or
// holding a brain pane. A remembered id or a session terminal alone is not enough: either can point at
// a space of the person's own work.
function isBrain(space, allPanes) {
  if (space.named === true && space.name === SPACE_NAME) return true;
  for (const t of space.tabs) for (const p of allPanes) if (p.tab === t.id && p.mod === "brain") return true;
  return false;
}

// The brain space among the brain's own: the id remembered in shared(), else the one holding a
// terminal in `labelled` (the store's session), else the first. Null when there is none. Pure.
export function pickSpace(known, all, allPanes, labelled) {
  const own = [];
  for (const s of all) if (isBrain(s, allPanes)) own.push(s);
  for (const s of own) if (s.id === known) return s.id;
  for (const p of allPanes) {
    if (!labelled.includes(p.terminal)) continue;
    for (const s of own) for (const t of s.tabs) if (t.id === p.tab) return s.id;
  }
  return own[0]?.id ?? null;
}

export function findSpace(ui) {
  const label = ui?.session?.label ?? "";
  const eq = label.indexOf("=");
  const labelled = [];
  if (eq > 0) {
    const key = label.slice(0, eq);
    const want = label.slice(eq + 1);
    for (const term of terminals()) {
      if (term.labels?.[key] !== want) continue;
      for (const id of [term.address, term.id]) if (id) labelled.push(id);
    }
  }
  return pickSpace(getSpace(), spaces(), panes(), labelled);
}

export async function waitFor(find, cx) {
  for (let n = 0; n < 40; n++) {
    await cx.sleep(100);
    const got = find();
    if (got) return got;
  }
  return null;
}

// Adds the tab of one view (a plan.js `create` entry) last in the space, without moving anyone's
// focus. Resolves the new tab's id, or null when it did not appear. The new tab is the one not seen
// before that carries the name asked for, so a tab another copy adds meanwhile is not taken for it.
export async function addTab(c, spaceId, cx) {
  const before = new Set(allTabIds());
  run("tab.new", { space: spaceId, mod: c.mod, props: c.props, name: c.name, focus: false });
  return waitFor(() => {
    for (const s of spaces()) if (s.id === spaceId) for (const t of s.tabs) if (!before.has(t.id) && t.name === c.name) return t.id;
    return null;
  }, cx);
}

// Starts a tab with `tab.new` arguments `args` and resolves its id once it exists (null when it did
// not appear). run() returns null, so the new tab is the one not there before; `args.name`, when set,
// must match, so a tab another copy adds at the same moment is not taken for it.
export async function newTab(args, cx) {
  const before = new Set(allTabIds());
  run("tab.new", args);
  return waitFor(() => {
    for (const s of spaces()) for (const t of s.tabs) if (!before.has(t.id) && (!args.name || t.name === args.name)) return t.id;
    return null;
  }, cx);
}

// The terminal of the first terminal pane of a tab, or null.
export function tabTerminal(tabId) {
  for (const p of panes()) if (p.tab === tabId && p.terminal) return p.terminal;
  return null;
}

// Is the brain space the shown one? (A capture "about" the focused item only makes sense there.)
export function spaceShown() {
  const id = getSpace();
  if (!id) return false;
  for (const s of spaces()) if (s.id === id) return s.active === true;
  return false;
}

// Adds the tab every view of `ui` lacks, one at a time. Two writers (the opener and the shown copy)
// may run at once, so each step plans again from what exists now, skips a view that gained a tab
// meanwhile, and records only its own tab into a fresh read of brain.tabs. Resolves the view ids it
// added.
export async function addMissing(ui, spaceId, cx) {
  const added = [];
  const tried = new Set();
  for (;;) {
    const next = planTabs(ui, getTabs(), liveTabIds(spaceId)).create.find((c) => !tried.has(c.id));
    if (!next) return added;
    tried.add(next.id);
    const id = await addTab(next, spaceId, cx);
    if (!id) continue;
    const tabs = getTabs();
    tabs[next.id] = id;
    putTabs(tabs);
    added.push(next.id);
  }
}

// Makes the space: a shell tab first, because a space cannot start with a mod tab. Resolves
// {space, shell} (ids), or null when the space did not appear. `focus: false` keeps what is shown.
export async function makeSpace(folder, cx, focus = true) {
  const before = new Set();
  for (const s of spaces()) before.add(s.id);
  run("space.new", { name: SPACE_NAME, folder, tab: "shell", machine: "", ...(focus ? {} : { focus: false }) });
  const space = await waitFor(() => {
    for (const s of spaces()) if (!before.has(s.id)) return s;
    return null;
  }, cx);
  return space ? { space: space.id, shell: space.tabs[0]?.id ?? null } : null;
}

export const closeTab = (id) => run("tab.close", { id, confirmed: true });
export const selectTab = (id) => run("tab.select", { id });
export const selectSpace = (id) => run("space.select", { id });
