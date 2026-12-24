"""UI feedback helpers (success, error, warning, info banners)."""

from __future__ import annotations

import streamlit as st

from app.components.problems import explain


def success(message: str) -> None:
    st.success(message)


def error(message: str) -> None:
    st.error(message)


def warning(message: str) -> None:
    st.warning(message)


def info(message: str) -> None:
    st.info(message)


def api_error(exc: Exception, *, action: str = "saved") -> None:
    """Say in plain words what an APIError stopped; ``action`` as in ``explain``."""
    st.error(explain(exc, action=action))
