"""Shared HTTP client for the open_datEAUbase REST API."""

from .base import ClientResources, DateaubaseClient
from .errors import APIError

__all__ = ["APIError", "ClientResources", "DateaubaseClient"]
