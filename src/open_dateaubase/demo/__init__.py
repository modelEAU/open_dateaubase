"""Demo data for a fresh organization, entered through the API.

``load(client)`` fills the organization the client is signed in to. The
client must act as a platform administrator: the demo equipment needs
entries in the shared equipment-model catalog.
"""

from __future__ import annotations

from open_dateaubase.client import APIError, DateaubaseClient

from . import base, calibration, presentation
from ._vocab import Vocabulary


def load(client: DateaubaseClient) -> bool:
    """Load the demo data; return False if the organization already holds it."""
    try:
        watershed_id = base.load_watershed(client)
    except APIError as exc:
        if exc.status_code == 409:
            return False
        raise
    vocab = Vocabulary(client)
    plant = base.load_plant(client, watershed_id)
    base.load_lab(client, vocab, plant)
    base.load_provenance(client, vocab, plant)
    presentation.load(client, vocab, plant)
    calibration.load(client, vocab, plant)
    return True


__all__ = ["load"]
