"""Empty context for the Data Explorer page in AppTests.

Besides the time series under test, the page loads context around each stream:
quality-code names, campaigns, lineage, equipment and context events, and
annotations. ``patch_empty_context`` answers all of those with "nothing
recorded". Enter it before a test's own patches so the test's data wins.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timezone
from unittest.mock import patch

PAGE = "app.pages.explore"
DATA = "app.components.explore_data"


def _empty_pedigree(stream_id: int, **_window: object) -> dict:
    return {"stream_id": stream_id, "deployments": []}


def patch_empty_context(stack: ExitStack) -> None:
    for target in (
        f"{PAGE}.list_quality_codes",
        f"{PAGE}.list_campaigns_lookup",
        f"{PAGE}.list_channels",
        f"{PAGE}.list_all_sampling_locations",
        f"{PAGE}.list_events",
        f"{PAGE}.get_equipment_events",
        f"{DATA}.get_context_events",
        f"{DATA}.get_equipment_events",
        f"{DATA}._api_list_annotations_for_channel",
        f"{DATA}._api_list_annotations_for_series",
        "app.api_client.list_quality_codes",
    ):
        stack.enter_context(patch(target, return_value=[]))
    for target in (f"{PAGE}.get_stream_pedigree", f"{DATA}.get_stream_pedigree"):
        stack.enter_context(patch(target, side_effect=_empty_pedigree))


def record_graph(stack: ExitStack) -> dict:
    """Keep what the page last sends to the graph, which AppTest cannot see into.

    ``canvas`` holds the graph's own data (streams, plots, selection, open note),
    ``notes`` the annotations and events, ``feeds`` each stream's header by key.
    """
    sent: dict = {"canvas": None, "notes": [], "feeds": {}}

    def feed(key: str, header: dict, body: bytes = b"") -> None:
        if key == "notes":
            sent["notes"] = header["notes"]
        else:
            sent["feeds"][key] = header

    stack.enter_context(patch("app.components.workspace.feed", side_effect=feed))
    stack.enter_context(
        patch("app.components.workspace.canvas", side_effect=lambda data, **_: sent.update(canvas=data))
    )
    return sent


def select(at, key: str, start: str, end: str | None = None, **more: object) -> None:
    """Seed the selection a drag (or, without ``end``, a click on one reading) makes on the
    graph, with the Record panel open. Times are UTC. Call before the first ``run()``."""

    def epoch(text: str) -> float:
        return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()

    at.session_state["explore_sel"] = {
        "a": epoch(start), "b": epoch(end or start), "key": key, "point": end is None, **more,
    }
    for name, t in (("rec_start", start), ("rec_end", end or start)):
        at.session_state[name] = datetime.fromisoformat(t)
    at.session_state["explore_panel"] = "Record"
