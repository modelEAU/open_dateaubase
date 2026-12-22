"""The recording lifecycle: where a campaign stands, and what to do next.

Pure data in, printed state out — no Streamlit, so the recording sheet (Home) and
any story page can ask the same question without re-deriving it. This is the
product's own logic: the stages are the acts of recording, in order.
"""

from __future__ import annotations

from datetime import datetime, timezone

# The stages of recording, in the order a researcher meets them.
STAGE_ORDER = (
    "Site registered",
    "Sampling locations",
    "Equipment placed",
    "Acquisition set up",
    "Streams bound",
    "Laboratory results",
)

# What to do when a stage is the first thing missing: heading, explanation, action,
# and the page that performs it.
STAGE_ACTIONS = {
    "Site registered": (
        "Create your first site.",
        "A site is the place your data comes from. Everything else — equipment, channels, "
        "campaigns and readings — belongs to one.",
        "Open the site wizard",
        "site_wizard.py",
    ),
    "Sampling locations": (
        "Add a sampling location to this campaign.",
        "A location is where a sample is taken. Without one, results have nowhere to belong.",
        "Open the campaign",
        "campaigns.py",
    ),
    "Equipment placed": (
        "Place the equipment this campaign will use.",
        "Equipment carries the probes and loggers that produce the sensor readings.",
        "Open the campaign",
        "campaigns.py",
    ),
    "Acquisition set up": (
        "Set up a data acquisition system.",
        "The acquisition system is how the plant's signals reach this database.",
        "Add a data acquisition system",
        "data_acquisition_systems.py",
    ),
    "Streams bound": (
        "Bind a channel and you can start recording.",
        "Until a channel is bound to this campaign, no sensor reading can be filed against it.",
        "Open the field-system wizard",
        "field_system_wizard.py",
    ),
    "Laboratory results": (
        "Link a laboratory so lab results can be recorded.",
        "Lab data arrives as results against samples; a laboratory is who analysed them.",
        "Add a laboratory",
        "laboratories.py",
    ),
}

ALL_DONE = (
    "Record your next measurement.",
    "Every stage is in place. Add a reading, or log something that happened at the plant.",
    "Record a measurement",
    "sensor_ingest.py",
)


def age_state(last_point) -> tuple[str, str]:
    """Freshness as a fact: ``(mark kind, label)``. Never a traffic light.

    Freshness depends on the importer task, which the database does not own — so
    this states how old the last point is and nothing more.
    """
    if not last_point:
        return ("todo", "no data")
    try:
        ts = datetime.fromisoformat(str(last_point).replace("Z", "+00:00"))
    except ValueError:
        return ("todo", "unknown")
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    hours = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
    if hours <= 6:
        return ("done", "fresh")
    if hours <= 48:
        return ("todo", "aging")
    return ("void", "stale")


def stages(campaign: dict, overview: dict) -> list[tuple[str, str, str]]:
    """The campaign's recording stages as ``(state, label, note)``.

    ``state`` is ``done`` / ``todo``; the label is one of :data:`STAGE_ORDER`.
    """
    campaign = campaign or {}
    overview = overview or {}

    def state(has_content: bool) -> str:
        return "done" if has_content else "todo"

    counts = {
        "Site registered": len(campaign.get("site_names") or []),
        "Sampling locations": len(overview.get("sampling_points") or []),
        "Equipment placed": len(overview.get("equipment") or []),
        "Acquisition set up": len(overview.get("data_acquisition_systems") or []),
        "Streams bound": len(overview.get("freshness") or []),
        "Laboratory results": len(overview.get("lab_series") or []),
    }
    return [
        (state(counts[label] > 0), label, str(counts[label]) if counts[label] else "none")
        for label in STAGE_ORDER
    ]


def next_action(stage_rows: list[tuple[str, str, str]]) -> tuple[str, str, str, str]:
    """The single action the sheet should be asking for: ``(heading, body, cta, page file)``."""
    for state, label, _note in stage_rows:
        if state != "done" and label in STAGE_ACTIONS:
            return STAGE_ACTIONS[label]
    return ALL_DONE
