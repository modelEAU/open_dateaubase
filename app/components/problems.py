"""Plain-language API problems.

The API returns FastAPI ``detail`` payloads — for a 422 that is a *list of dicts*
naming schema fields. Rendering it raw leaks the schema and gives the user
nothing to act on. Everything user-facing goes through :func:`explain`.
"""

from __future__ import annotations

import re

from app.components.wording import words

# Field names that are safe to show, mapped to the words a researcher uses.
_FIELD_WORDS = {
    "site_id": "site",
    "campaign_id": "campaign",
    "person_id": "person",
    "channel_id": "channel",
    "parameter_id": "parameter",
    "unit_id": "unit",
    "lab_id": "laboratory",
    "sampling_point_id": "sampling location",
    "equipment_id": "equipment",
    "name": "name",
    "start_date": "start date",
    "end_date": "end date",
    "value": "value",
}


def _field_phrase(loc: list) -> str:
    """Turn a Pydantic ``loc`` list into a short human phrase."""
    if not loc:
        return "a required field"
    last = str(loc[-1])
    return _FIELD_WORDS.get(last) or words(last.removesuffix("_id"))


def _from_validation(message: str) -> str | None:
    """Recover a readable sentence from a FastAPI 422 payload, if it is one."""
    if not message or message.lstrip()[:1] not in "[{":
        return None
    fields = re.findall(r"['\"]loc['\"]\s*:\s*\[([^\]]*)\]", message)
    missing = re.findall(r"['\"]type['\"]\s*:\s*['\"]([a-z_]+)['\"]", message)
    if not fields:
        return None
    names = []
    for f in fields[:4]:
        parts = [p.strip().strip("'\"") for p in f.split(",") if p.strip()]
        phrase = _field_phrase(parts)
        if phrase not in names:
            names.append(phrase)
    if len(names) == 1:
        what = names[0]
    else:
        what = ", ".join(names[:-1]) + " and " + names[-1]
    if missing and all(m.startswith("missing") for m in missing):
        return f"a required value is missing — {what}"
    return f"these values were rejected — {what}"


def explain(exc: object, *, action: str = "saved") -> str:
    """A plain sentence naming what went wrong and what happens next.

    ``action`` is the past-tense verb for the thing that did *not* happen
    ("saved", "deleted", "recorded").
    """
    status = getattr(exc, "status_code", None)
    message = getattr(exc, "message", None) or str(exc)

    readable = _from_validation(message)
    if readable:
        return f"Nothing was {action}: {readable}. Check the form and try again."

    if status == 422 and message and message.lstrip()[:1] not in "[{":
        return f"Nothing was {action}: {message}"
    if status == 422:
        return f"Nothing was {action}: some required values are missing or out of range. Check the form and try again."
    if status == 409 and message and not message.startswith("The database rejected"):
        return f"Nothing was {action}: {message}"
    if status == 409:
        return f"Nothing was {action}: that change conflicts with something already recorded. Reload the page and try again."
    if status == 401 or status == 403:
        return "Your session is not allowed to do that. Sign in again, or ask a platform admin for access."
    if status == 404:
        return "That record no longer exists — someone else may have removed it. Reload the page."
    if status == 503:
        return "The database is not reachable right now. Nothing was {a}, and no data was lost.".format(a=action)
    if "Cannot reach API" in message or "Connection" in message:
        return f"The API server is not reachable — nothing was {action}. Once it is running, reload this page."
    return f"Nothing was {action}: the server reported a problem. Reload the page; if it persists, tell a platform admin."
