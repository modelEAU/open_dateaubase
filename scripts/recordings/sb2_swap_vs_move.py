"""Swapping a sensor on a wire versus moving a sensor. Wizards stop at review."""
from __future__ import annotations

from _common import parse_args, session

WINDOW = ("2024-12-01", "2026-11-20")


def main() -> None:
    args = parse_args(__doc__)
    with session(args, "sb2") as r:
        page = r.page

        # 1a. The swap that already happened, in the stream's story.
        r.open_page("Visualize Data", "Add streams")
        r.set_window(*WINDOW)
        r.add_stream("Turbidity", "Influent / Turbidity (TEST_Turb-001/Turbidity)")
        inspect = page.get_by_role("button", name="🔬").first
        r.reveal(inspect)
        inspect.click()
        r.settle(2500)
        story = page.get_by_text("Stream Story").first
        r.reveal(story)
        story.click()
        r.settle(1500)
        r.reveal(page.get_by_text("Where it's been"))
        r.shot("1a_story")
        r.pause(4)

        # 1b. Change Wiring: same wire, a new probe, a future date.
        r.open_page("Move a sensor", "Equipment Move")
        page.get_by_role("tab", name="Change Wiring").click()
        r.settle(1500)
        r.pick("Equipment *", "TEST_Turb-001")
        r.shot("1b_wiring_equipment")
        r.pause(3)
        r.click_button("Next ▶")
        r.pick("Destination signal interface *", "SI-01", exact=False)
        r.set_date("Rewire date *", "2026-12-01")
        r.set_time("Rewire time (UTC) *", "08:00")
        r.shot("1c_wiring_details")
        r.pause(3)
        r.click_button("Next ▶")
        r.shot("1d_wiring_event")
        r.click_button("Next ▶")
        confirm = page.get_by_role("button", name="Confirm Rewire")
        r.highlight(confirm)
        r.shot("1e_wiring_review")
        r.pause(4)
        r.click_button("Cancel")  # discard the wizard state; nothing saved

        # 2. Change Location: a sensor moves and starts a new stream there.
        page.get_by_role("tab", name="Change Location").click()
        r.settle(1500)
        r.pick("Equipment *", "TEST_Turb-001")
        r.pause(2)
        r.click_button("Next ▶")
        r.pick("Destination sampling point *", "Primary effluent", exact=False)
        r.pick("Campaign *", "Routine Operations 2026", exact=False)
        r.set_date("Move date *", "2026-12-01")
        r.set_time("Move time (UTC) *", "08:00")
        r.shot("2a_location_details")
        r.pause(3)
        r.click_button("Next ▶")
        r.click_button("Next ▶")
        confirm = page.get_by_role("button", name="Confirm Move")
        r.highlight(confirm)
        r.shot("2b_location_review")
        r.pause(4)
        r.click_button("Cancel")

        # 3. Two streams, one sensor; one stream, two sensors.
        r.open_page("Visualize Data", "Add streams")
        r.set_window(*WINDOW)
        r.add_stream("Turbidity", "Influent / Turbidity (TEST_Turb-001/Turbidity)")
        r.add_stream("Turbidity", "Final effluent / Turbidity (TEST_Turb-001/Turbidity-FE)")
        r.reveal(r.chart())
        r.shot("3_two_streams")
        r.pause(4)


if __name__ == "__main__":
    main()
