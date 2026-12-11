// Render-snapshot harness for the tab plans: the opener's and the shown copy's decisions
// (plan.js) over a brain.ui/1 fixture, printed as lines.
import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { planLines, planTabs } from "./plan.js";
import FIXTURE from "./fixture.js";

export default class PlanHarness extends View {
  render(_cx) {
    const lines = planLines(planTabs(FIXTURE.ui, FIXTURE.tabs, FIXTURE.live));
    return v_flex().size_full().children(lines.map((l, i) => div().id(`pl-${i}`).child(l)));
  }
}
