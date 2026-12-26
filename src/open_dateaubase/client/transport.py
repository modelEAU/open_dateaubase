"""Core HTTP transport and resource base classes for the open_datEAUbase client."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol, Self

import httpx

from .errors import APIError


class Requester(Protocol):
    """Protocol implemented by transports backing resource sub-clients."""

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: dict[str, Any] | None = None,
        files: Any = None,
        return_: str = "json",
        read_only: bool = False,
        allow_404: bool = False,
    ) -> Any: ...


class _Resource:
    """Base class for resource-grouped sub-clients."""

    def __init__(self, client: Requester) -> None:
        self._client = client

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: dict[str, Any] | None = None,
        files: Any = None,
        return_: str = "json",
        read_only: bool = False,
        allow_404: bool = False,
    ) -> Any:
        return self._client.request(
            method,
            path,
            params=params,
            json=json,
            data=data,
            files=files,
            return_=return_,
            read_only=read_only,
            allow_404=allow_404,
        )


class TransportClient:
    """Pooled synchronous httpx transport with per-request auth injection.

    Owns one ``httpx.Client`` reused across calls. Never stores ``Authorization``
    on the shared ``httpx.Client.headers`` so callers using ``token_provider`` can
    safely share one pooled client across concurrent user sessions.
    """

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        token_provider: Callable[[], str | None] | None = None,
        timeout: float = 30.0,
        on_unauthorized: Callable[[], None] | None = None,
        on_mutation: Callable[[], None] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._token_provider = token_provider
        self._on_unauthorized = on_unauthorized
        self._on_mutation = on_mutation
        self._client = httpx.Client(
            base_url=self._base_url,
            timeout=timeout,
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying pooled ``httpx.Client``."""
        self._client.close()

    def _resolve_token(self) -> str | None:
        if self._token_provider is not None:
            return self._token_provider()
        return self._token

    def raw_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: dict[str, Any] | None = None,
        files: Any = None,
    ) -> tuple[httpx.Response, bool]:
        """Execute an HTTP request on the pooled client with per-request auth."""
        tok = self._resolve_token()
        headers = {"Authorization": f"Bearer {tok}"} if tok else None
        try:
            response = self._client.request(
                method,
                path,
                params=params,
                json=json,
                data=data,
                files=files,
                headers=headers,
            )
        except httpx.ConnectError as exc:
            raise APIError(503, "Cannot reach API") from exc
        except httpx.TransportError as exc:
            timed_out = isinstance(exc, httpx.TimeoutException)
            message = (
                "The API took too long to answer."
                if timed_out
                else "The connection to the API was lost."
            )
            if method.upper() != "GET":
                message += " The change may have been saved; check before sending it again."
            raise APIError(504 if timed_out else 503, message) from exc
        return response, bool(tok)

    def handle_response(
        self,
        response: httpx.Response,
        *,
        had_token: bool,
        allow_404: bool = False,
    ) -> None:
        """Handle 401 callbacks and raise ``APIError`` on non-2xx responses."""
        if allow_404 and response.status_code == 404:
            return
        if response.status_code == 401 and had_token and self._on_unauthorized is not None:
            self._on_unauthorized()
        if not response.is_success:
            try:
                body = response.json()
                detail = body.get("detail", response.text) if isinstance(body, dict) else response.text
            except (ValueError, TypeError):
                detail = response.text
            raise APIError(response.status_code, str(detail))

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: dict[str, Any] | None = None,
        files: Any = None,
        return_: str = "json",
        read_only: bool = False,
        allow_404: bool = False,
    ) -> Any:
        """Send an HTTP request, handle errors/callbacks, and decode the body."""
        response, had_token = self.raw_request(
            method,
            path,
            params=params,
            json=json,
            data=data,
            files=files,
        )
        if allow_404 and response.status_code == 404:
            return None
        self.handle_response(response, had_token=had_token)
        if method.upper() != "GET" and not read_only and self._on_mutation is not None:
            self._on_mutation()
        if return_ == "content":
            return response.content
        if not response.content:
            return None
        return response.json()
