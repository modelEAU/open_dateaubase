"""UI feedback helpers (success, error, warning, info banners)."""

from __future__ import annotations

import streamlit as st


def success(message: str) -> None:
    st.success(message)


def error(message: str) -> None:
    st.error(message)


def warning(message: str) -> None:
    st.warning(message)


def info(message: str) -> None:
    st.info(message)


def api_error(exc: Exception) -> None:
    """Display a user-friendly message for an APIError."""
    message = getattr(exc, "message", str(exc))
    st.error(f"API error: {message}")
