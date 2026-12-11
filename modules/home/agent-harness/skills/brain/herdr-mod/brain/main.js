// One mod, one copy per tab of the brain space: props.view is a view id from `brain ui --json`.
// Everything is in common/view.js, which assemble.py copies beside this file.
import { BrainView } from "./view.js";

export default class Brain extends BrainView {}
