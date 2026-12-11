// Render-snapshot harness for the undo dialog.
import { UndoDialog } from "./capture.js";
import FIXTURE from "./fixture.js";

export default class Harness extends UndoDialog {
  begin(_cx) { this.seed(FIXTURE); }
}
