"""Labels versus comments, filed at the right level. The annotate flow ends before saving."""
from __future__ import annotations

from _common import parse_args, session


def show_overlay_table(r, step: str) -> None:
    """Scroll to the annotations table that lists what the chart draws."""
    r.reveal(r.page.get_by_role("heading", name="Annotations & equipment events"))
    r.shot(step)
    r.pause(3)


def main() -> None:
    args = parse_args(__doc__)
    with session(args, "sb6") as r:
        page = r.page

        # 1. Raw turbidity around the first annotations.
        window = ("2025-02-10", "2025-03-20")
        r.open_page("Visualize Data", "Add streams")
        r.set_window(*window)
        r.add_stream("Turbidity", "Influent / Turbidity (TEST_Turb-001/Turbidity)")
        r.reveal(r.chart())
        r.shot("1_window")
        r.pause(3)

        # 2. The exclusion on this stream: label and comment.
        r.hover_date("2025-02-19", window, y_frac=0.3)
        r.shot("2a_exclusion_on_chart")
        r.pause(3)
        show_overlay_table(r, "2b_exclusion_row")

        # 3. The bypass, filed on the sampling point.
        r.reveal(r.chart())
        r.hover_date("2025-03-11", window, y_frac=0.3)
        r.shot("3a_bypass_on_chart")
        r.pause(3)
        show_overlay_table(r, "3b_bypass_row")

        # 4. The storm, filed on the plant.
        window = ("2025-09-08", "2025-09-18")
        r.set_window(*window)
        r.reveal(r.chart())
        r.hover_date("2025-09-12T22:00", window, y_frac=0.3)  # middle of the storm band
        r.shot("4a_storm_on_chart")
        r.pause(3)
        show_overlay_table(r, "4b_storm_row")

        # 5. The intensive sampling, filed on the campaign.
        window = ("2025-04-15", "2025-05-01")
        r.set_window(*window)
        r.reveal(r.chart())
        r.shot("5a_sampling_on_chart")
        r.pause(3)
        show_overlay_table(r, "5b_sampling_row")

        # 6. The annotate flow: brush a range, choose the level, a label and a comment.
        r.reveal(r.chart())
        canvas = r.chart()
        box = canvas.bounding_box()
        assert box, "chart canvas not found"
        x, y, w, h = box["x"], box["y"], box["width"], box["height"]
        record = page.get_by_role("button", name="Record what happened")
        for right_offset in (66, 88, 44):  # the brush icons are drawn on the canvas
            page.mouse.click(x + w - right_offset, y + 20)
            r.settle(400)
            page.mouse.move(x + w * 0.35, y + h * 0.15)
            page.mouse.down()
            page.mouse.move(x + w * 0.60, y + h * 0.85, steps=12)
            page.mouse.up()
            r.settle(2000)
            if record.count():
                break
        r.shot("6a_range_selected")
        r.pause(2)
        r.click_button("Record what happened")
        dialog = page.get_by_role("dialog")
        dialog.wait_for()
        r.shot("6b_dialog_default")
        r.pause(3)
        dialog.get_by_role("combobox", name="What did this happen to?").click()
        page.get_by_role("option", name="where it sits", exact=False).first.click()
        r.settle(1500)
        dialog.get_by_role("combobox", name="What happened to it?").click()
        page.get_by_role("option").nth(1).click()  # first kind after the "none" entry
        r.settle(1500)
        dialog.locator("textarea").first.fill("Two-point check at 0 and 100 NTU.")
        r.settle(800)
        r.shot("6c_dialog_filled")
        r.highlight(dialog.get_by_role("button", name="Record", exact=True))
        r.pause(4)
        page.keyboard.press("Escape")  # leave without saving
        r.settle(1500)

        # 7. A label as small as one point.
        window = ("2026-08-10", "2026-08-14")
        r.set_window(*window)
        r.reveal(r.chart())
        r.hover_date("2026-08-12", window, y_frac=0.3)
        r.shot("7a_spike_on_chart")
        r.pause(3)
        show_overlay_table(r, "7b_spike_row")


if __name__ == "__main__":
    main()
