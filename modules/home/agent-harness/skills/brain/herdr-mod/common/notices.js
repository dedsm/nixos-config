// Every notification the mod posts (design v21 §4.2, §8.3). herdr may keep a notification's text, so a
// body names an item only by its stem (neutral for a sensitive page), never by its title, and never
// carries a captured text (a raw capture's toast names the file brain wrote, whose name the person
// chose for it). This is the one file that calls notify(); the source scan checks that, and
// that nothing here reads a title.
import { notify } from "herdr";

// The toast texts, as pure functions: snapshot-tested.
export const savedText = (about) => ({
  title: "Saved to the inbox",
  body: about ? `about ${about} · committed · click to undo` : "committed · click to undo",
});
export const savedRawText = (path) => ({
  title: "Saved as a raw capture",
  body: path ? `${path} · committed` : "committed",
});
export const removedText = () => ({ title: "Removed from the inbox", body: "a second commit; nothing else changed" });
export const doneText = (message) => ({ title: "Done", body: message ? `committed: ${message}` : "committed" });
export const sentText = (message) => ({ title: "Hand-off", body: message });
export const problemText = (message) => ({ title: "Not done", body: message });

const SECONDS = 1000;

// Saved: the toast whose click opens the undo dialog.
export const saved = (about, undoable) => notify({
  ...savedText(about), level: "success", timeout: 10 * SECONDS,
  ...(undoable ? { action: { name: "mod.open", args: { name: "brain-undo" } } } : {}),
});
export const savedRaw = (path) => notify({ ...savedRawText(path), level: "success", timeout: 10 * SECONDS });
export const removed = () => notify({ ...removedText(), level: "info", timeout: 6 * SECONDS });
export const done = (message) => notify({ ...doneText(message), level: "success", timeout: 6 * SECONDS });
export const sent = (message) => notify({ ...sentText(message), level: "info", timeout: 6 * SECONDS });
export const problem = (message) => notify({ ...problemText(message), level: "warning", timeout: 10 * SECONDS });
