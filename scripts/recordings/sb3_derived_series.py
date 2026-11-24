"""Derived series and where they come from: the recipe behind each processed series."""
from __future__ import annotations

from _common import parse_args, session

WINDOW = ("2026-07-01", "2026-11-20")
SPIKES = ("2026-08-12", "2026-09-03", "2026-10-07")


def main() -> None:
    args = parse_args(__doc__)
    with session(args, "sb3") as r:
        page = r.page

        # 1. The raw signal, with a few odd spikes.
        r.open_page("Visualize Data", "Add streams")
        r.set_window(*WINDOW)
        r.add_stream("Turbidity", "Aerobic zone outlet / Turbidity (TEST_Turb-001/Turbidity)")
        r.reveal(r.chart())
        r.shot("1_raw")
        r.pause(3)

        # 2. Provenance panel -> Downstream -> plot the fault flag (found by its name).
        page.get_by_role("button", name="🔬").first.click()
        r.settle(2500)
        r.reveal(page.get_by_text("🔬 Provenance"))
        downstream = page.locator("[data-testid='stExpander']").filter(has_text="Downstream")
        downstream.get_by_text("Downstream").first.click()
        r.settle(1000)
        r.shot("2a_downstream")
        r.pause(3)
        flag_card = downstream.locator("[data-testid='stVerticalBlock']").filter(
            has_text="fault detection"
        ).last
        flag_card.scroll_into_view_if_needed()
        flag_card.get_by_role("button", name="plot").click()
        r.settle(3500)
        r.reveal(r.chart())
        for day in SPIKES:
            r.hover_date(day, WINDOW)
            r.pause(1.5)
        r.shot("2b_flag_plotted")
        r.pause(2)

        # 3. Provenance of the flag: the exact method, version and settings.
        downstream = page.locator("[data-testid='stExpander']").filter(has_text="Downstream")
        downstream.locator("[data-testid='stVerticalBlock']").filter(
            has_text="fault detection"
        ).last.get_by_role("button", name="inspect").click()
        r.settle(2500)
        r.reveal(page.get_by_text("🔬 Provenance"))
        page.get_by_text("Steps", exact=True).first.click()
        r.settle(1500)
        r.shot("3_flag_steps")
        r.pause(5)

        # 4. The demo chain: raw -> cleaned -> smoothed -> gap-filled.
        crumb = page.get_by_role("button", name="CH-17")
        crumb.first.click()
        r.settle(2000)
        downstream = page.locator("[data-testid='stExpander']").filter(has_text="Downstream")
        page.get_by_text("Lineage", exact=True).first.click()
        r.settle(1500)
        downstream.get_by_text("Downstream").first.click()
        r.settle(1000)
        downstream.get_by_role("button", name="inspect").nth(2).click()  # gap-filled
        r.settle(2500)
        r.reveal(page.get_by_text("🔬 Provenance"))
        page.get_by_text("Lineage", exact=True).first.click()
        r.settle(1500)
        r.shot("4a_chain_lineage")
        r.pause(4)
        page.get_by_text("Steps", exact=True).first.click()
        r.settle(1500)
        r.shot("4b_chain_steps")
        r.pause(4)


if __name__ == "__main__":
    main()
