"""Calibration and validation history for one ammonium sensor. Stops before saving."""
from __future__ import annotations

from _common import parse_args, session


def main() -> None:
    args = parse_args(__doc__)
    with session(args, "sb4") as r:
        page = r.page

        # 1. Sensor drift over the full year.
        r.open_page("Calibration & Fouling", "Calibration & Fouling")
        r.pick("Equipment", "TEST_NH4-A")
        r.pick("Channel", "TEST_NH4-A/Ammonium")
        r.set_date("Date range", "2025-11-01", nth=0)
        r.set_date("Date range", "2026-10-31", nth=1)
        page.get_by_text("Sensor drift", exact=True).first.click()
        r.settle(2500)
        r.reveal(page.get_by_text("Error over time").first)
        r.shot("1_sensor_drift")
        r.pause(4)

        # 2. Sensor vs reference, as found and then reconstructed.
        r.reveal(page.get_by_role("heading", name="Sensor vs reference"))
        r.shot("2a_as_found")
        r.pause(3)
        page.get_by_text("Reconstructed", exact=True).first.click()
        r.settle(2500)
        r.reveal(page.get_by_role("heading", name="Sensor vs reference"))
        r.shot("2b_reconstructed")
        r.pause(4)

        # 3. Fouling drift: bias against days since the previous cleaning.
        page.get_by_text("Fouling drift", exact=True).first.click()
        r.settle(2500)
        r.reveal(page.get_by_role("heading", name="Fouling bias vs days since previous cleaning"))
        r.shot("3_fouling")
        r.pause(4)

        # 4. Calibration parameters over time, overlaying the second sensor.
        heading = page.get_by_role("heading", name="Calibration parameters over time")
        r.reveal(heading)
        overlay = page.get_by_role("combobox", name="Overlay other sensors")
        r.reveal(overlay)
        overlay.click()
        page.get_by_role("option", name="TEST_NH4-B/Ammonium").click()
        r.settle(2500)
        page.keyboard.press("Escape")
        r.reveal(heading)
        r.shot("4_parameters")
        r.pause(4)

        # 5. The reconstruction would be saved here; stop on the button.
        save = page.get_by_role("button", name="Save as derived series")
        r.highlight(save)
        r.shot("5_save_button")
        r.pause(4)


if __name__ == "__main__":
    main()
