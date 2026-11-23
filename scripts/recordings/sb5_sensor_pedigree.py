"""A sensor's pedigree: everything that ever happened to one probe."""
from __future__ import annotations

from _common import parse_args, session


def main() -> None:
    args = parse_args(__doc__)
    with session(args, "sb5") as r:
        page = r.page

        # 1. One page for the whole life of the probe.
        r.open_page("Equipment Story", "Equipment Story")
        r.pick("Equipment", "TEST_Turb-001")
        r.shot("1_header")
        r.pause(3)

        # 2. Scroll the timeline: commissioning to the move to final effluent.
        r.reveal(page.get_by_role("heading", name="Lifetime"))
        r.scroll(-120)
        r.shot("2_timeline_top")
        for i in range(1, 6):
            r.pause(2.5)
            r.scroll(420)
            r.shot(f"2_timeline_scroll{i}")

        # 3. Streams produced and the annotations on them.
        r.reveal(page.get_by_role("heading", name="Streams produced"))
        r.shot("3a_streams")
        r.pause(3)
        r.reveal(page.get_by_role("heading", name="Annotations on this equipment's streams"))
        r.shot("3b_annotations")
        r.pause(3)


if __name__ == "__main__":
    main()
