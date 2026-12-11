// Everything that reaches brain: the one place that runs a program. The mod renders what these
// return and decides nothing about it (design v21 §1.1): no store file is read here either,
// brain parses the store and hands over versioned JSON.
import { exec } from "herdr";
import { BRAIN, STORE } from "./config.js";

// The contract majors this mod renders. A test holds them equal to brain.py's CONTRACTS and to the
// schema files, so a major changes on both sides in one commit (design §6.4).
export const MAJORS = {
  "brain.ui": 1,
  "brain.day": 1,
  "brain.pages": 1,
  "brain.page": 1,
  "brain.series": 1,
  "brain.prep": 1,
  "brain.meetings": 1,
  "brain.reviews": 1,
  "brain.perf": 1,
  "brain.evidence": 1,
  "brain.inbox": 1,
  "brain.module": 1,
};

export const SCRATCH_STORE = STORE;
export const firstLine = (s) => String(s ?? "").trim().split("\n")[0];

// A development copy (a checkout's brain.py, not under /nix/store) works on a scratch store only:
// reads cache into the store, and the real one must never be reached from a checkout (§8.1).
export function guard() {
  const script = BRAIN[BRAIN.length - 1] ?? "";
  if (!STORE && !script.startsWith("/nix/store/")) {
    return "development copy: config.js names no STORE, and a checkout's brain.py never works on the real store";
  }
  return null;
}

// Runs a brain read and parses its JSON. Resolves {doc, error}; never rejects.
export async function readBrain(argv, timeout = 30000) {
  const bad = guard();
  if (bad) return { doc: null, error: bad };
  let r;
  try {
    r = await exec(BRAIN[0], [...BRAIN.slice(1), ...(STORE ? ["--store", STORE] : []), ...argv], { timeout });
  } catch (e) {
    return { doc: null, error: `cannot run brain: ${firstLine(e?.message ?? e)}` };
  }
  let doc = null;
  try { doc = JSON.parse(r.stdout); } catch (_e) { doc = null; }
  if (!doc || typeof doc !== "object") {
    return { doc: null, error: firstLine(r.stderr) || firstLine(r.stdout) || `brain exited ${r.code}` };
  }
  return { doc, error: null };
}

// Opens a web link in the person's browser (the terminal-style link click is ours to handle).
export async function openUrl(url) {
  // scan-allow-begin:opencmd
  for (const cmd of ["xdg-open", "open"]) {
  // scan-allow-end:opencmd
    try { await exec(cmd, [url], { timeout: 10000 }); return true; } catch (_e) { /* try the next */ }
  }
  return false;
}

// "brain.day/1" -> {name, major}.
export function parseSchema(s) {
  const m = /^(brain\.[a-z]+)\/(\d+)$/.exec(String(s ?? ""));
  return m ? { name: m[1], major: Number(m[2]) } : null;
}

// The contracts whose major the CLI speaks differently from this mod: [{name, cli, mod}].
export function skewOf(ui) {
  const out = [];
  for (const [name, mod] of Object.entries(MAJORS)) {
    const cli = ui?.contracts?.[name];
    if (cli !== undefined && cli !== mod) out.push({ name, cli, mod });
  }
  return out;
}

export const skewText = (s) =>
  `brain CLI speaks ${s.name}/${s.cli}; this brain space understands /${s.mod} — rebuild (darwin-rebuild / nixos-rebuild switch)`;

// A loaded document whose own schema is not the major this mod renders, or null.
export function docSkew(doc, name) {
  const s = parseSchema(doc?.schema);
  if (!s || s.name !== name) return { name, cli: "?", mod: MAJORS[name] };
  return s.major === MAJORS[name] ? null : { name, cli: s.major, mod: MAJORS[name] };
}

// "store v22, CLI v21 — rebuild" when the store is newer than the CLI, else null.
export function storeSkew(ui) {
  const s = ui?.store;
  if (s && s.version != null && s.cli_version != null && s.version > s.cli_version) {
    return `store v${s.version}, CLI v${s.cli_version} — rebuild (darwin-rebuild / nixos-rebuild switch)`;
  }
  return null;
}

// ---- the refresh filter: brain.ui/1 `watch` says which changed paths matter -----------------
const globs = {};
function globRe(g) {
  if (!globs[g]) {
    const body = g.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*\*/g, "\u0000").replace(/\*/g, "[^/]*").replace(/\u0000/g, ".*");
    globs[g] = new RegExp(`^${body}$`);
  }
  return globs[g];
}
const hit = (list, rel) => {
  for (const g of list ?? []) { const re = globRe(g); if (re.test(rel) || re.test(`${rel}/`)) return true; }
  return false;
};
// True when a watchFolder path means "reload": the store itself (everything), a git path brain
// lists, or anything not ignored. `watch` is brain.ui/1's {include, include_git, ignore}.
export function relevant(path, root, watch) {
  const rel = path === root ? "" : path.startsWith(`${root}/`) ? path.slice(root.length + 1) : path;
  if (rel === "") return true;
  if (hit(watch?.include_git, rel)) return true;
  if (hit(watch?.ignore, rel)) return false;
  return hit(watch?.include, rel);
}
