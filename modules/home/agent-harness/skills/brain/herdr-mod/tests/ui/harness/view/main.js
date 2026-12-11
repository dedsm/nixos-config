// Render-snapshot harness: the real BrainView, shown a fixture instead of loading anything. It never
// runs a program (herdr-app check runs init() for real, exec included), so a snapshot is the same on
// every run. fixture.js is written by tests/ui/run.py from the golden documents.
import { BrainView } from "./view.js";
import FIXTURE from "./fixture.js";

export default class Harness extends BrainView {
  begin(cx) { this.seed(FIXTURE, cx); }
}
