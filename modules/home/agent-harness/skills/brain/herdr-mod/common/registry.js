// The renderer registry: a view's `kind` (from brain.ui/1) -> the module that draws it, and the
// contracts it needs. It names kinds; it is not a tab list (the tabs are brain's `views`). A kind
// not found here is a newer brain's: the view says so instead of guessing (design §6.4).
import { own } from "./ui.js";
import * as today from "./today.js";
import * as meetings from "./meetings.js";
import * as reviews from "./reviews.js";
import * as inbox from "./inbox.js";
import * as browse from "./browse.js";
import * as moduleView from "./module.js";

const KINDS = {
  today,
  meetings,
  reviews,
  inbox,
  browse,
  people: browse,
  module: moduleView,
};

export const rendererFor = (kind) => own(KINDS, kind) ?? null;

// The read the People view runs: a `person` input picks from the same pages (brain gave the command).
export function peopleCommand(ui) {
  for (const v of ui?.views ?? []) if (v.kind === "people") return v.command;
  return null;
}
