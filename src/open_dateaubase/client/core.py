"""System, authentication, organization, and admin resources."""

from __future__ import annotations

from typing import Any

from .transport import _Resource
from .errors import APIError


class HealthResource(_Resource):
    """Health check endpoint."""

    def get(self) -> dict[str, Any]:
        return self._request("GET", "/health")


class SetupResource(_Resource):
    """First-run instance setup endpoints."""

    def status(self) -> dict[str, Any]:
        return self._request("GET", "/setup")

    def needed(self) -> bool:
        try:
            return bool(self.status()["needed"])
        except APIError:
            return False

    def complete(
        self,
        code: str,
        email: str,
        first_name: str,
        last_name: str,
        password: str,
        org_name: str,
    ) -> dict[str, Any]:
        body = {
            "code": code,
            "email": email,
            "first_name": first_name,
            "last_name": last_name,
            "password": password,
            "org_name": org_name,
        }
        return self._request("POST", "/setup", json=body)


class AuthResource(_Resource):
    """Authentication, session, and invitation endpoints."""

    def accept_invite(
        self,
        token: str,
        email: str,
        password: str,
        first_name: str | None = None,
        last_name: str | None = None,
    ) -> dict[str, Any]:
        body = {
            "token": token,
            "email": email,
            "password": password,
            "first_name": (first_name or "").strip() or None,
            "last_name": (last_name or "").strip() or None,
        }
        return self._request("POST", "/auth/invites/accept", json=body)

    def login(self, email: str, password: str) -> dict[str, Any]:
        return self._request("POST", "/auth/login", json={"email": email, "password": password})

    def logout(self) -> dict[str, Any] | None:
        return self._request("POST", "/auth/logout")

    def me(self) -> dict[str, Any]:
        return self._request("GET", "/auth/me")

    def list_orgs(self) -> list[dict[str, Any]]:
        return self._request("GET", "/auth/orgs")

    def switch_org(self, org_id: int) -> dict[str, Any]:
        return self._request("POST", "/auth/switch-org", json={"org_id": org_id})

    def create_invite(self, role: str) -> dict[str, Any]:
        return self._request("POST", "/auth/invites", json={"role": role})


class OrgResource(_Resource):
    """Organization and service-token management endpoints."""

    def create(self, name: str) -> dict[str, Any]:
        return self._request("POST", "/orgs", json={"name": name})

    def list_members(self) -> list[dict[str, Any]]:
        return self._request("GET", "/org/members")

    def list_members_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/org/members/lookup")

    def set_member_role(self, user_id: int, role: str) -> dict[str, Any]:
        return self._request("PATCH", f"/org/members/{user_id}", json={"role": role})

    def remove_member(self, user_id: int) -> None:
        self._request("DELETE", f"/org/members/{user_id}")

    def list_service_tokens(self) -> list[dict[str, Any]]:
        return self._request("GET", "/org/service-tokens")

    def create_service_token(self, label: str) -> dict[str, Any]:
        return self._request("POST", "/org/service-tokens", json={"label": label})

    def revoke_service_token(self, token_id: int) -> None:
        self._request("DELETE", f"/org/service-tokens/{token_id}")


class AdminResource(_Resource):
    """Admin table browser and audit log endpoints."""

    def list_tables(self) -> list[dict[str, Any]]:
        return self._request("GET", "/admin/tables")

    def read_table(self, table: str, limit: int = 200) -> dict[str, Any]:
        return self._request("GET", f"/admin/tables/{table}", params={"limit": limit})

    def get_audit_logs(
        self,
        *,
        user_id: int | None = None,
        author: str | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        from_dt: str | None = None,
        to_dt: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if user_id is not None:
            params["user_id"] = user_id
        if author:
            params["author"] = author
        if action:
            params["action"] = action
        if resource_type:
            params["resource_type"] = resource_type
        if from_dt:
            params["from_dt"] = from_dt
        if to_dt:
            params["to_dt"] = to_dt
        return self._request("GET", "/audit/logs", params=params)
