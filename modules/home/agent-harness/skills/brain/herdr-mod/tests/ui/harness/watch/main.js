// Render-snapshot harness for the refresh filter: which changed paths reload a view, given the
// `watch` patterns of a brain.ui/1 fixture.
import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { relevant } from "./data.js";
import FIXTURE from "./fixture.js";

export default class WatchHarness extends View {
  render(_cx) {
    return v_flex().size_full().children(FIXTURE.paths.map((p, i) =>
      div().id(`w-${i}`).child(`${relevant(p, FIXTURE.root, FIXTURE.watch) ? "reload" : "ignore"}  ${p}`)));
  }
}
