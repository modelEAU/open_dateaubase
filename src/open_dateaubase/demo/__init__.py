"""Demo data for a fresh organization, entered through the API.

Three fictional studies share one synthetic season, 4 May to 20 December 2026:

- ``town_plant``: a small town's treatment plant that keeps its own sensors
  honest with its own laboratory;
- ``surveillance``: a wastewater-based epidemiology campaign over several cities;
- ``pilot_plant``: a pilot where campaigns move instruments around while
  operation goes on.

The last week, 14 to 20 December, is left in the files that ``source_files``
writes, for the importer to bring in.

``load(client)`` fills the organization the client is signed in to. The
client must act as a platform administrator: the demo adds equipment models,
parameters and units to the catalog every organization shares.
"""

from __future__ import annotations

from open_dateaubase.client import APIError, DateaubaseClient

from . import pilot_plant, surveillance, town_plant, university
from ._entry import Book
from ._vocab import Vocabulary


def load(client: DateaubaseClient) -> bool:
    """Load the demo data; return False if the organization already holds it.

    The first record is the town's watershed, whose name is unique in an
    organization, so a repeated load stops there and leaves nothing behind.
    """
    book = Book(client, Vocabulary(client))
    try:
        town_plant.load(book)
        university.load(book)
        surveillance.load(book)
        pilot_plant.load(book)
    except APIError as exc:
        if exc.status_code == 409 and not book.people:
            return False
        raise
    return True


__all__ = ["load"]
