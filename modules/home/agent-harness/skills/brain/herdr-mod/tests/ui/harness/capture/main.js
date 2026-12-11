// Render-snapshot harness for the capture dialog: shown a state, never loads or runs anything.
import { CaptureDialog } from "./capture.js";
import FIXTURE from "./fixture.js";

export default class Harness extends CaptureDialog {
  begin(_cx) { this.seed(FIXTURE); }
}
