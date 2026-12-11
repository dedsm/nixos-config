// The session tab, and the other terminals the mod starts (design v21 §2.6, §3.5, §3.7).
//
// The session is the store's agent terminal: found by its label `brain.store=<path>`, made on first
// need with `tab.new {argv, task}`, never typed into unless it is an agent whose status allows it
// (`hc send --if idle`, never forced). Judgment is the session's; this file only moves text.
// The decisions are pure functions over what herdr reports, so they are snapshot-tested
// (tests/ui, "session" and "close").
import { closeOverlay, focused, openOverlay, terminals, panes, spaces } from "herdr";
import { labelTerminal, sendToTerminal, terminalArgv } from "./data.js";
import { fillHandoff, OPEN_KEY } from "./handoffs.js";
import { addWatch, clock, dropWatch, getPending, getSpace, getStrip, getWatch, putPending, putSpace, putStrip } from "./state.js";
import { closeTab, findSpace, newTab, selectTab, tabTerminal, waitFor } from "./tabs.js";

// Another copy that is making the session has this long before we stop waiting for its label.
const PENDING_MS = 10000;
const POLL_MS = 1500;
// A listed tab's program is looked at this often while the tab is young, and a tab that is still a
// shell this long after it was listed is taken for one whose program ended before the first look.
const FAST_POLL_MS = 200;
const GRACE_MS = 8000;

// scan-allow-begin:agent_status
// herdr's status of an agent. A hand-off is typed into one that is exactly at its prompt (`idle`), with
// `hc send --if idle` so a status that changed since the read makes hc refuse. Everything else types
// nothing and says why: `working` (typing into a turn that is running would interleave with it),
// `done` (a turn finished while the person was elsewhere: hc takes only idle or working, and the
// session is not at rest until its tab has been looked at: `s` shows it, which herdr counts as seen),
// `blocked` (a dialog waits for the person) and anything else. These are herdr's agent states, not a
// store's.
const SEND_WHEN = "idle";
const BUSY = "working";
const FINISHED = "done";
const WAITING = "blocked";
// scan-allow-end:agent_status

const labelKey = (label) => String(label ?? "").split("=")[0];
const labelValue = (label) => String(label ?? "").split("=").slice(1).join("=");

// The terminals carrying the session label key, as plain facts, in herdr's order (space, tab, pane:
// layout order, not creation order, so "last" below means the last one placed in the layout):
// {address, value, agent, status, tab, inSpace}.
export function labelledTerminals(label) {
  const key = labelKey(label);
  if (!key) return [];
  const tabOf = {};
  for (const p of panes()) if (p.terminal) tabOf[p.terminal] = p.tab;
  const space = getSpace();
  const inSpace = new Set();
  for (const s of spaces()) if (s.id === space) for (const t of s.tabs) inSpace.add(t.id);
  const out = [];
  for (const t of terminals()) {
    const value = t.labels?.[key];
    if (value === undefined || value === null) continue;
    const address = t.address ?? t.id;
    out.push({ address, value, agent: t.program?.agent === true, status: t.status ?? null,
      tab: tabOf[address] ?? null, inSpace: inSpace.has(tabOf[address]) });
  }
  return out;
}

// What a hand-off should do, from the labelled terminals and the store this space shows (the label
// value). Pure.
//   {do: "create"}                       no session: make one with the hand-off as its task
//   {do: "create", dropLabel: <t>}       the labelled terminal's agent exited (it is a shell now):
//                                        take its label off and make a new session
//   {do: "send", terminal, ifStatus, tab}  type it, only while it still is idle
//   {do: "refuse", message}              type nothing
export function sessionPlan(store, terms) {
  const mine = [];
  for (const t of terms) if (t.value === store) mine.push(t);
  if (mine.length === 0) {
    let elsewhere = null;
    for (const t of terms) if (t.inSpace) elsewhere = t;
    if (elsewhere) return { do: "refuse", message: `the session tab works in ${elsewhere.value}, this space shows ${store}` };
    return { do: "create" };
  }
  // several terminals for one store (rare: a copy made by hand): the last in the layout wins
  const t = mine[mine.length - 1];
  if (!t.agent) return { do: "create", dropLabel: t.address };
  // scan-allow-begin:agent_status
  if (t.status === WAITING) return { do: "refuse", message: "The session is waiting for you — open it (s)" };
  if (t.status === BUSY) return { do: "refuse", message: "The session is busy with a turn — wait for it, or open it (s)" };
  if (t.status === FINISHED) return { do: "refuse", message: "The session finished a turn you have not seen — open it (s), then send again" };
  if (t.status !== SEND_WHEN) return { do: "refuse", message: `the session's status is ${t.status ?? "unknown"}: open it (s)` };
  // scan-allow-end:agent_status
  return { do: "send", terminal: t.address, ifStatus: SEND_WHEN, tab: t.tab };
}

export function planText(plan) {
  if (plan.do === "create") return plan.dropLabel ? `create a new session (${plan.dropLabel} is a shell now: its label comes off)` : "create the session with the hand-off as its task";
  if (plan.do === "send") return `send to ${plan.terminal} only while it is ${plan.ifStatus}`;
  return `refuse: ${plan.message}`;
}

// ---- making and reaching the session ---------------------------------------------------------

// Makes the session tab with `task` as its first message and labels its terminal. {ok, message, tab}.
export async function startSession(ui, task, show, cx) {
  const store = ui.session?.folder ?? ui.store?.path;
  putPending({ store, since: clock() });
  try {
    const args = { name: "session", folder: store, argv: ui.session.argv, focus: show === true };
    if (task) args.task = task;
    const space = getSpace();
    if (space) args.space = space;
    const tab = await newTab(args, cx);
    if (!tab) return { ok: false, message: "the session tab did not appear", tab: null };
    const terminal = await waitFor(() => tabTerminal(tab), cx);
    if (!terminal) return { ok: false, message: "the session started, but its terminal was not found to label", tab };
    const r = await labelTerminal(terminal, ui.session.label);
    if (!r.ok) return { ok: false, message: `the session started but could not be labelled: ${r.error}`, tab };
    return { ok: true, message: task ? `started a session with this hand-off (${terminal})` : `started a session (${terminal})`, tab, terminal };
  } finally {
    putPending(null);
  }
}

// Types `text` into the session, or makes it with `text` as its task. {ok, message}.
export async function handOff(ui, text, show, cx) {
  const label = ui.session?.label;
  if (!label) return { ok: false, message: "this brain.ui names no session" };
  const store = labelValue(label);
  const pending = getPending();
  if (pending && pending.store === (ui.session.folder ?? ui.store?.path)) {
    // Another copy is making the session: wait for its label instead of making a second one, until
    // it is done (it clears the marker) or the marker is older than PENDING_MS.
    const has = () => labelledTerminals(label).some((t) => t.value === store);
    while (!has() && getPending() && clock() < pending.since + PENDING_MS) await cx.sleep(100);
  }
  const plan = sessionPlan(store, labelledTerminals(label));
  if (plan.do === "refuse") return { ok: false, message: plan.message };
  if (plan.do === "create") {
    if (plan.dropLabel) await labelTerminal(plan.dropLabel, `${labelKey(label)}=`);
    return startSession(ui, text, show, cx);
  }
  const r = await sendToTerminal(plan.terminal, plan.ifStatus, text);
  if (!r.ok) return { ok: false, message: `nothing was typed: ${r.error}` };
  if (show && plan.tab) selectTab(plan.tab);
  return { ok: true, message: `sent to the session (${plan.terminal})` };
}

// `s`: show the session tab, making it when there is none (or its agent exited).
export async function openSession(ui, cx) {
  const label = ui.session?.label;
  if (!label) return { ok: false, message: "this brain.ui names no session" };
  const plan = sessionPlan(labelValue(label), labelledTerminals(label));
  if (plan.do === "refuse") {
    const found = labelledTerminals(label);
    const mine = found.length > 0 ? found[found.length - 1] : null;
    if (mine?.tab) { selectTab(mine.tab); return { ok: true, message: plan.message }; }
    return { ok: false, message: plan.message };
  }
  if (plan.do === "send") {
    if (plan.tab) selectTab(plan.tab);
    return { ok: true, message: `the session is ${plan.terminal}` };
  }
  if (plan.dropLabel) await labelTerminal(plan.dropLabel, `${labelKey(label)}=`);
  const first = fillHandoff(ui, OPEN_KEY, {});
  return startSession(ui, first.text, true, cx);
}

// ---- the session strip (ctrl-shift-s) --------------------------------------------------------
// The session shown over whatever tab is in front, in a full-width dialog that takes the keyboard: the
// same terminal as the session tab, which stays where it is (herdr shows one terminal in a pane and an
// overlay at once, never in two panes). A second press closes it. Pure: `focus` is herdr's focused(),
// `strip` the {overlay, terminal} the last press opened.
//   {do: "close", overlay}   the strip is up and has the keyboard
//   {do: "show"}             anything else (a strip closed by a click beside it leaves a stale id)
export function stripPlan(focus, strip) {
  if (strip && focus && focus.pane === null && focus.terminal === strip.terminal) return { do: "close", overlay: strip.overlay };
  return { do: "show" };
}

// The space brain-open makes (its tabs hold the views).
const SPACE_NAME = "brain";
// The share of the window the strip takes.
const STRIP = { width: 1, height: 0.45 };

// The session's terminal, made (in the brain space, unfocused) when there is none or its agent exited.
// A session that is busy, finished a turn or waits for the person is still the one to show. {ok,
// terminal, message}.
async function sessionTerminal(ui, cx) {
  const label = ui.session?.label;
  if (!label) return { ok: false, message: "this brain.ui names no session" };
  const store = labelValue(label);
  const plan = sessionPlan(store, labelledTerminals(label));
  if (plan.do === "send") return { ok: true, terminal: plan.terminal };
  if (plan.do === "refuse") {
    const mine = [];
    for (const t of labelledTerminals(label)) if (t.value === store) mine.push(t);
    if (mine.length > 0) return { ok: true, terminal: mine[mine.length - 1].address };
    return { ok: false, message: plan.message };
  }
  if (plan.dropLabel) await labelTerminal(plan.dropLabel, `${labelKey(label)}=`);
  // made in the brain space when there is one (else in the space in front, like any new tab)
  const space = findSpace(ui, SPACE_NAME);
  if (space) putSpace(space);
  const first = fillHandoff(ui, OPEN_KEY, {});
  const r = await startSession(ui, first.text, false, cx);
  return r.ok ? { ok: true, terminal: r.terminal } : { ok: false, message: r.message };
}

// ctrl-shift-s, first half, run at the press before anything is awaited (a dialog that opens or closes
// moves the keyboard, so the focus is read while it still says where the person is): closes the strip
// when it is up. True when it closed it.
export function closeStripIfUp() {
  const plan = stripPlan(focused(), getStrip());
  if (plan.do !== "close") return false;
  closeOverlay(plan.overlay);
  putStrip(null);
  return true;
}

// Second half: the session's terminal (made when there is none). {ok, terminal, message}.
export const findSessionTerminal = (ui, cx) => sessionTerminal(ui, cx);

// Shows `terminal` in the strip. Call it after the calling overlay has closed itself, in the same
// synchronous step: the overlay opened last has the keyboard.
export function showStrip(terminal) {
  const overlay = openOverlay({ kind: "dialog", width: STRIP.width, height: STRIP.height,
    layout: { type: "column", children: [{ type: "block", content: { terminal } }] } });
  putStrip({ overlay, terminal });
}

// ---- edit and unlock tabs --------------------------------------------------------------------
// What to do about a tab's terminal that runs a program and then falls back to a shell: wait while it
// has not run yet, note that it ran, and close it once it is a shell again (the manual run checks
// that no idle shell tab is left). `term` is {shell} or null (no terminal in the tab any more); `age`
// is the ms since the tab was listed (null when unknown). A shell that was never seen running, listed
// longer ago than GRACE_MS, is a program that ended between two looks (unlock with the PIN already
// cached): it is closed too, not waited for forever.
export function closePlan(seen, term, age = null) {
  if (!term) return seen ? "close" : "wait";
  if (term.shell === false) return "seen";
  if (term.shell === true && (seen || (age !== null && age > GRACE_MS))) return "close";
  return "wait";
}

function terminalFacts(tabId) {
  const address = tabTerminal(tabId);
  if (!address) return null;
  for (const t of terminals()) if ((t.address ?? t.id) === address) return { shell: t.program?.shell };
  return null;
}

function tabExists(tabId) {
  for (const s of spaces()) for (const t of s.tabs) if (t.id === tabId) return true;
  return false;
}

// Closes the tabs listed in shared("brain.watch") once their program is done; forgets one that is
// gone. Runs for the life of a copy that lasts (a view's tab): the copy that starts an edit or unlock
// tab may be an overlay (a refusal or the capture dialog), which closes within a second and takes its
// tasks with it, so it only lists the tab. Several copies run this at once: closing a tab twice is
// harmless, and each copy notes for itself that it has seen the program run. A tab listed while no
// copy is open is closed by the next copy that starts once it is a shell again (or has been one past
// the grace).
export async function closeWatched(cx) {
  const seen = {};
  for (;;) {
    const listed = getWatch();
    const now = clock();
    let young = false;
    for (const w of listed) if (now - w.since < GRACE_MS) young = true;
    await cx.sleep(young ? FAST_POLL_MS : POLL_MS);
    for (const { id, since } of getWatch()) {
      if (!tabExists(id)) { dropWatch(id); delete seen[id]; continue; }
      const plan = closePlan(seen[id] === true, terminalFacts(id), clock() - since);
      if (plan === "seen") seen[id] = true;
      if (plan === "close") { closeTab(id); dropWatch(id); delete seen[id]; }
    }
  }
}

// Runs `args` of the CLI in a new focused tab, named `name`; the tab is closed when it is done
// (closeWatched).
async function runInTab(ui, name, args, cx) {
  const store = ui.store?.path;
  const space = getSpace();
  const spec = { name, folder: store, argv: terminalArgv(args, store), focus: true };
  if (space) spec.space = space;
  const tab = await newTab(spec, cx);
  if (!tab) return { ok: false, message: `the ${name} tab did not appear` };
  addWatch(tab);
  return { ok: true, message: `${name} opened` };
}

// `e`: edit a page in the person's editor (brain edit gates and commits it when the editor exits).
export const openEdit = (ui, stem, cx) => runInTab(ui, `edit ${stem}`, ["edit", stem], cx);
// Unlock: pinentry asks for the PIN in that terminal or its own window; the app never handles keys.
export const openUnlock = (ui, cx) => runInTab(ui, "unlock", ["encrypt", "--unlock"], cx);
