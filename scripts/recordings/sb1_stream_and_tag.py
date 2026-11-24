"""A stream, and who produced it: one measurement point across a sensor swap."""
from __future__ import annotations

from _common import parse_args, session

WINDOW = ("2024-12-01", "2026-11-20")


def main() -> None:
    args = parse_args(__doc__)
    with session(args, "sb1") as r:
        page = r.page

        # 1. One turbidity stream over two years.
        r.open_page("Visualize Data", "Add streams")
        r.set_window(*WINDOW)
        r.add_stream("Turbidity", "Influent / Turbidity (TEST_Turb-001/Turbidity)")
        r.reveal(r.chart())
        r.shot("1_stream")
        r.pause(3)

        # 2. Level steps: influent, primary effluent, aerobic zone.
        for day in ("2025-03-01", "2025-10-01", "2026-04-01"):
            r.hover_date(day, WINDOW)
            r.pause(1.5)
        r.shot("2_level_steps")

        # 3. The probe swap on 2026-07-01 does not break the stream.
        r.hover_date("2026-07-01", WINDOW, y_frac=0.45)
        r.pause(3)
        r.shot("3_swap")

        # 4. Stream Story: where it has been.
        inspect = page.get_by_role("button", name="🔬").first
        r.reveal(inspect)
        inspect.click()
        r.settle(2500)
        story = page.get_by_text("Stream Story").first
        r.reveal(story)
        story.click()
        r.settle(1500)
        r.reveal(page.get_by_text("Where it's been"))
        r.shot("4_where_its_been")
        r.pause(4)


if __name__ == "__main__":
    main()
