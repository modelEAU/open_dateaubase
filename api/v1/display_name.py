"""How a person's name is shown."""

from __future__ import annotations


def display_name(first_name: str, last_name: str) -> str:
    """The name shown for a person; composed from first and last name, never stored."""
    return f"{first_name} {last_name}"
