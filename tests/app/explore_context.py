"""Empty context for the Data Explorer page in AppTests.

Besides the time series under test, the page loads context around each stream:
quality-code names, campaigns, lineage, equipment and context events, and
annotations. ``patch_empty_context`` answers all of those with "nothing
recorded". Enter it before a test's own patches so the test's data wins.
"""
from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

PAGE = "app.pages.explore"
DATA = "app.components.explore_data"


def _empty_pedigree(stream_id: int, **_window: object) -> dict:
    return {"stream_id": stream_id, "deployments": []}


def patch_empty_context(stack: ExitStack) -> None:
    for target in (
        f"{PAGE}.list_quality_codes",
        f"{PAGE}.list_campaigns_lookup",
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
