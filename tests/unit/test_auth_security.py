"""Password hashing, login rate limiting and token revocation.

Covers:
- PBKDF2-HMAC-SHA256 >= 600,000 iterations and transparent legacy re-hash on login
- Per-account sliding-window rate limiting returning 429 + Retry-After
- Failed login auditing without logging plaintext passwords
- JWT claims (jti, iat, iss, aud, exp <= 4h) and strict validation on decode
- Token revocation through the account's TokenVersion on logout and password change
- Restricted local bootstrap file for one-time setup code (not in stdout logs)
- Streamlit/shared-client logout integration
"""

from __future__ import annotations

import json
import os
import stat
import time
from unittest.mock import MagicMock, patch

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import settings
import api.database as database
from api.database import get_db
from api.main import app
from api.v1.endpoints import auth as auth_endpoint
from api.v1.endpoints import setup
from api.v1.errors import AuthenticationError, TooManyRequestsError
from api.v1.rate_limit import SlidingWindowRateLimiter, auth_rate_limiter
from api.v1.services.auth_service import (
    JWT_AUDIENCE,
    JWT_ISSUER,
    PBKDF2_ITERATIONS,
    AuthService,
)
from open_dateaubase.client import DateaubaseClient


def _make_user(password_hash: str, **overrides) -> dict:
    base = {
        "user_id": 7,
        "email": "sec@example.com",
        "first_name": "Sec",
        "last_name": "User",
        "full_name": "Sec User",
        "password_hash": password_hash,
        "is_active": True,
        "is_verified": True,
        "token_version": 0,
        "is_platform_admin": False,
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00",
    }
    return {**base, **overrides}


def _ensure_strong_secret(monkeypatch: pytest.MonkeyPatch) -> str:
    secret = "test-secret-key-with-at-least-32-characters-for-sec08"  # gitleaks:allow
    monkeypatch.setattr(settings, "auth_secret", secret)
    return secret


# ---------------------------------------------------------------------------
# 1. Password hashing >= 600,000 iterations & legacy transparent re-hash
# ---------------------------------------------------------------------------


class TestPasswordHashingHardening:
    def test_new_hashes_use_at_least_600k_iterations(self):
        svc = AuthService(MagicMock())
        stored = svc._hash_password("CorrectHorseBatteryStaple!")
        algo, iters_str, salt, digest = stored.split("$", 3)

        assert algo == "pbkdf2_sha256"
        assert int(iters_str) >= 600_000
        assert PBKDF2_ITERATIONS >= 600_000
        assert salt
        assert digest
        assert svc._verify_password("CorrectHorseBatteryStaple!", stored) is True

    def test_legacy_100k_hash_verifies_and_rehashes_on_login(self, monkeypatch):
        _ensure_strong_secret(monkeypatch)
        repo = MagicMock()
        svc = AuthService(repo)
        legacy_hash = svc._hash_password("legacy-pass-123", iterations=100_000)
        assert legacy_hash.startswith("pbkdf2_sha256$100000$")

        user = _make_user(legacy_hash)
        repo.get_user_by_email.return_value = user
        repo.first_org_id.return_value = 3
        repo.org_membership.return_value = {"role": "member", "person_id": 11}

        result = svc.login("sec@example.com", "legacy-pass-123")
        assert "access_token" in result

        repo.update_password_hash.assert_called_once()
        uid, upgraded_hash = repo.update_password_hash.call_args.args
        assert uid == 7
        assert int(upgraded_hash.split("$", 3)[1]) >= 600_000
        assert svc._verify_password("legacy-pass-123", upgraded_hash) is True


# ---------------------------------------------------------------------------
# 2. Rate limiting (429 + Retry-After) & failed login audit logging
# ---------------------------------------------------------------------------


class TestRateLimitingAndFailedLoginAudit:
    @pytest.mark.no_auth_override
    def test_repeated_failed_logins_trigger_429_with_retry_after_and_audit(self, monkeypatch):
        _ensure_strong_secret(monkeypatch)
        auth_rate_limiter.configure(account_limit=3, window_seconds=60.0, enabled=True)
        try:
            repo = MagicMock()
            svc_helper = AuthService(repo)
            user = _make_user(svc_helper._hash_password("real-password"))
            repo.get_user_by_email.return_value = user
            repo.first_org_id.return_value = 4

            # The real get_db runs; each connection opened is kept to inspect.
            opened: list[MagicMock] = []

            def _open(*_args, **_kwargs):
                opened.append(MagicMock())
                return opened[-1]

            monkeypatch.setattr(database, "get_connection", _open)
            monkeypatch.setattr(auth_endpoint, "get_connection", _open)
            with (
                patch("api.v1.endpoints.auth.AuthRepository", return_value=repo),
                patch("api.v1.endpoints.auth.AuditRepository") as audit_cls,
                TestClient(app) as client,
            ):
                for _ in range(3):
                    r = client.post(
                        "/api/v1/auth/login",
                        json={"email": "sec@example.com", "password": "wrong-secret-password"},
                    )
                    assert r.status_code == 401

                # 4th attempt exceeds per-account limit of 3 -> 429 with Retry-After.
                blocked = client.post(
                    "/api/v1/auth/login",
                    json={"email": "sec@example.com", "password": "wrong-secret-password"},
                )
                assert blocked.status_code == 429
                assert int(blocked.headers["Retry-After"]) >= 1

                # Failed attempts recorded in AuditRepository without plaintext password.
                assert audit_cls.return_value.log.call_count == 3
                for call in audit_cls.return_value.log.call_args_list:
                    assert call.kwargs["action"] == "LOGIN_FAILED"
                    assert "wrong-secret-password" not in repr(call.kwargs)

                # Every rejected request rolls back (3 x 401, 1 x 429); each LOGIN_FAILED
                # record commits on a connection of its own.
                rolled_back = [c for c in opened if c.rollback.called]
                committed = [c for c in opened if c.commit.called]
                assert len(rolled_back) == 4
                assert len(committed) == 3
                assert not set(map(id, rolled_back)) & set(map(id, committed))
        finally:
            auth_rate_limiter.configure(account_limit=5, window_seconds=60.0, enabled=True)

    @pytest.mark.no_auth_override
    def test_rate_limit_applies_to_invites_accept_and_setup(self, monkeypatch, tmp_path):
        _ensure_strong_secret(monkeypatch)
        auth_rate_limiter.configure(account_limit=2, window_seconds=60.0, enabled=True)
        try:
            with (
                patch("api.v1.endpoints.auth.get_connection"),
                patch("api.v1.endpoints.auth.AuthRepository") as auth_repo_cls,
                TestClient(app) as client,
            ):
                auth_repo_cls.return_value.consume_invite.return_value = None
                for _ in range(2):
                    r = client.post(
                        "/api/v1/auth/invites/accept",
                        json={"token": "bad", "email": "a@example.com", "password": "password123"},
                    )
                    assert r.status_code == 400
                r429 = client.post(
                    "/api/v1/auth/invites/accept",
                    json={"token": "bad", "email": "A@example.com", "password": "password123"},
                )
                assert r429.status_code == 429
                assert "Retry-After" in r429.headers
                other = client.post(
                    "/api/v1/auth/invites/accept",
                    json={"token": "bad", "email": "b@example.com", "password": "password123"},
                )
                assert other.status_code == 400

            auth_rate_limiter.reset()
            monkeypatch.setattr(setup, "_code", "secret-code")
            monkeypatch.setattr(setup, "_done", False)
            monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "images"))
            with (
                patch.object(setup, "get_connection"),
                patch.object(setup, "_uninitialized", return_value=True),
                TestClient(app) as client,
            ):
                payload = {
                    "code": "wrong",
                    "email": "admin@example.com",
                    "first_name": "A",
                    "last_name": "B",
                    "password": "password123",
                    "org_name": "Org",
                }
                for _ in range(2):
                    assert client.post("/api/v1/setup", json=payload).status_code == 403
                # The setup code is one secret: changing the e-mail buys no new guesses.
                blocked = client.post("/api/v1/setup", json={**payload, "email": "other@example.com"})
                assert blocked.status_code == 429
                assert "Retry-After" in blocked.headers
        finally:
            auth_rate_limiter.configure(account_limit=5, window_seconds=60.0, enabled=True)

    def test_sliding_window_expires_after_window(self):
        now = 1000.0
        limiter = SlidingWindowRateLimiter(account_limit=2, window_seconds=10.0, clock=lambda: now)
        limiter.enforce("login", "u@example.com")
        limiter.enforce("login", "u@example.com")
        with pytest.raises(TooManyRequestsError) as exc_info:
            limiter.enforce("login", "u@example.com")
        assert exc_info.value.retry_after == 10

        now += 10.1
        limiter.enforce("login", "u@example.com")

    @pytest.mark.no_auth_override
    def test_failures_across_many_accounts_from_one_address_lock_no_one_out(self, monkeypatch):
        """Behind a reverse proxy every caller shares one address; that must not be one budget."""
        _ensure_strong_secret(monkeypatch)
        auth_rate_limiter.configure(account_limit=3, window_seconds=60.0, enabled=True)
        try:
            repo = MagicMock()
            repo.get_user_by_email.return_value = None
            # The real get_db runs; each connection opened is kept to inspect.
            opened: list[MagicMock] = []

            def _open(*_args, **_kwargs):
                opened.append(MagicMock())
                return opened[-1]

            monkeypatch.setattr(database, "get_connection", _open)
            monkeypatch.setattr(auth_endpoint, "get_connection", _open)
            try:
                with (
                    patch("api.v1.endpoints.auth.AuthRepository", return_value=repo),
                    patch("api.v1.endpoints.auth.AuditRepository"),
                    TestClient(app) as client,
                ):
                    for i in range(25):
                        r = client.post(
                            "/api/v1/auth/login",
                            json={"email": f"user{i}@example.com", "password": "wrong-password"},
                        )
                        assert r.status_code == 401
            finally:
                app.dependency_overrides.clear()
        finally:
            auth_rate_limiter.configure(account_limit=5, window_seconds=60.0, enabled=True)


# ---------------------------------------------------------------------------
# 3. JWT claims, TTL <= 4h, revocation on logout & password change
# ---------------------------------------------------------------------------


class TestJwtHardeningAndRevocation:
    def test_jwt_contains_standard_claims_and_max_4h_ttl(self, monkeypatch):
        secret = _ensure_strong_secret(monkeypatch)
        monkeypatch.delenv("APP_AUTH_TOKEN_TTL_HOURS", raising=False)
        svc = AuthService(MagicMock())

        before = time.time()
        token = svc._generate_token({"user_id": 7, "email": "sec@example.com", "token_version": 0}, org_id=2)
        after = time.time()

        claims = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
        )
        assert isinstance(claims["jti"], str) and len(claims["jti"]) == 32
        assert claims["iss"] == "open_dateaubase"
        assert claims["aud"] == "open_dateaubase-api"
        assert before - 1 <= claims["iat"] <= after + 1
        ttl = claims["exp"] - claims["iat"]
        assert 0 < ttl <= 4 * 3600 + 1

    def test_wrong_issuer_or_audience_is_rejected(self, monkeypatch):
        secret = _ensure_strong_secret(monkeypatch)
        svc = AuthService(MagicMock())
        now = time.time()
        bad_iss = jwt.encode(
            {"sub": "7", "jti": "abc", "iat": now, "exp": now + 60, "iss": "other", "aud": JWT_AUDIENCE},
            secret,
            algorithm="HS256",
        )
        bad_aud = jwt.encode(
            {"sub": "7", "jti": "abc", "iat": now, "exp": now + 60, "iss": JWT_ISSUER, "aud": "other"},
            secret,
            algorithm="HS256",
        )
        with pytest.raises(AuthenticationError):
            svc._decode_token(bad_iss)
        with pytest.raises(AuthenticationError):
            svc._decode_token(bad_aud)

    @pytest.mark.no_auth_override
    def test_logout_immediately_revokes_jwt(self, monkeypatch):
        _ensure_strong_secret(monkeypatch)
        repo = MagicMock()
        svc = AuthService(repo)
        user = _make_user(svc._hash_password("pass12345"))
        repo.get_user_by_id.return_value = user
        repo.org_membership.return_value = {"role": "member", "person_id": 11}

        repo.revoke_tokens.side_effect = lambda _uid: user.update(token_version=user["token_version"] + 1)

        token = svc._generate_token(user, org_id=3)
        app.dependency_overrides[get_db] = lambda: MagicMock()
        try:
            with (
                patch("api.v1.dependencies.AuthRepository", return_value=repo),
                patch("api.v1.endpoints.auth.AuthRepository", return_value=repo),
                patch("api.v1.endpoints.auth.AuditRepository") as audit_cls,
                TestClient(app) as client,
            ):
                headers = {"Authorization": f"Bearer {token}"}
                assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

                logout_resp = client.post("/api/v1/auth/logout", headers=headers)
                assert logout_resp.status_code == 200
                assert logout_resp.json() == {"status": "logged_out"}
                audit_cls.return_value.log.assert_called_once()
                assert audit_cls.return_value.log.call_args.kwargs["action"] == "LOGOUT"

                # Subsequent request with the same JWT is immediately rejected with 401.
                after_logout = client.get("/api/v1/auth/me", headers=headers)
                assert after_logout.status_code == 401
        finally:
            app.dependency_overrides.clear()

    @pytest.mark.no_auth_override
    def test_password_change_invalidates_prior_jwts(self, monkeypatch):
        _ensure_strong_secret(monkeypatch)
        repo = MagicMock()
        svc = AuthService(repo)
        user = _make_user(svc._hash_password("old-password-123"))
        repo.get_user_by_id.return_value = user
        repo.get_user_by_email.return_value = user
        repo.first_org_id.return_value = 3
        repo.org_membership.return_value = {"role": "member", "person_id": 11}

        def _update_hash(_uid: int, new_hash: str) -> None:
            user["password_hash"] = new_hash

        repo.update_password_hash.side_effect = _update_hash
        repo.revoke_tokens.side_effect = lambda _uid: user.update(token_version=user["token_version"] + 1)

        old_token = svc._generate_token(user, org_id=3)
        app.dependency_overrides[get_db] = lambda: MagicMock()
        try:
            with (
                patch("api.v1.dependencies.AuthRepository", return_value=repo),
                patch("api.v1.endpoints.auth.AuthRepository", return_value=repo),
                patch("api.v1.endpoints.auth.AuditRepository"),
                TestClient(app) as client,
            ):
                assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 200

                ch = client.post(
                    "/api/v1/auth/change-password",
                    json={"current_password": "old-password-123", "new_password": "new-password-456"},
                    headers={"Authorization": f"Bearer {old_token}"},
                )
                assert ch.status_code == 200

                # Previously issued JWT is now rejected with 401.
                assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401

                # Fresh login after password change produces a working JWT.
                new_login = client.post(
                    "/api/v1/auth/login",
                    json={"email": "sec@example.com", "password": "new-password-456"},
                )
                assert new_login.status_code == 200
                new_token = new_login.json()["access_token"]
                assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_token}"}).status_code == 200
        finally:
            app.dependency_overrides.clear()


    def test_revocation_is_read_from_the_account_not_the_process(self, monkeypatch):
        """A token older than the account's TokenVersion is refused by any API process."""
        _ensure_strong_secret(monkeypatch)
        repo = MagicMock()
        user = _make_user("unused")
        repo.get_user_by_id.return_value = user
        repo.org_membership.return_value = {"role": "member", "person_id": 11}
        token = AuthService(repo)._generate_token(user, org_id=3)

        user["token_version"] = 1  # revoked by another process, or before a restart
        with pytest.raises(AuthenticationError, match="revoked"):
            AuthService(repo).get_current_user_from_token(token)

        fresh = AuthService(repo)._generate_token(user, org_id=3)
        assert AuthService(repo).get_current_user_from_token(fresh)["user_id"] == user["user_id"]

    def test_token_without_version_is_rejected(self, monkeypatch):
        secret = _ensure_strong_secret(monkeypatch)
        now = time.time()
        unversioned = jwt.encode(
            {"sub": "7", "jti": "abc", "iat": now, "exp": now + 60, "iss": JWT_ISSUER, "aud": JWT_AUDIENCE},
            secret,
            algorithm="HS256",
        )
        with pytest.raises(AuthenticationError):
            AuthService(MagicMock())._decode_token(unversioned)


# ---------------------------------------------------------------------------
# 4. Setup code bootstrap file & client logout integration
# ---------------------------------------------------------------------------


class TestSetupCodeFileAndClientLogout:
    def test_setup_code_is_written_to_0600_file_and_omitted_from_logs(self, monkeypatch, tmp_path, capsys):
        monkeypatch.setattr(setup, "_code", None)
        monkeypatch.setattr(setup, "_done", False)
        monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "images"))

        with (
            patch.object(setup, "get_connection"),
            patch.object(setup, "_uninitialized", return_value=True),
            TestClient(app) as client,
        ):
            resp = client.get("/api/v1/setup")
        assert resp.status_code == 200

        code_file = setup.setup_code_file()
        assert code_file.exists()
        code = code_file.read_text(encoding="utf-8").strip()
        assert code
        if os.name == "posix":
            assert stat.S_IMODE(code_file.stat().st_mode) == 0o600
        captured = capsys.readouterr()
        log_text = captured.out + captured.err
        assert json.dumps(str(code_file))[1:-1] in log_text  # logs are JSON: backslashes escaped
        assert code not in log_text

    def test_shared_client_auth_logout_posts_to_auth_logout(self):
        seen: list[tuple[str, str, str | None]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append((request.method, request.url.path, request.headers.get("authorization")))
            return httpx.Response(200, json={"status": "logged_out"})

        with DateaubaseClient(
            "http://testserver/api/v1",
            token="jwt-123",
            transport=httpx.MockTransport(handler),
        ) as client:
            res = client.auth.logout()

        assert res == {"status": "logged_out"}
        assert seen == [("POST", "/api/v1/auth/logout", "Bearer jwt-123")]

    def test_streamlit_logout_calls_api_and_swallows_errors(self, monkeypatch):
        from app import api_client, auth

        mock_st = MagicMock()
        mock_st.session_state = {
            "authenticated": True,
            "access_token": "jwt-xyz",
            "user": {"user_id": 1},
            "_dev_auto_login_disabled": False,
        }
        mock_st.rerun.side_effect = RuntimeError("st.rerun")
        monkeypatch.setattr(auth, "st", mock_st)
        monkeypatch.setattr(api_client, "st", mock_st)

        # Verify 401/network errors in api_client.logout() do not abort UI logout.
        on_unauth = MagicMock()
        monkeypatch.setattr(api_client, "_on_unauthorized", on_unauth)
        with patch.object(api_client._api.auth, "logout", side_effect=api_client.APIError(401, "expired")):
            with pytest.raises(RuntimeError, match="st.rerun"):
                auth.logout()

        on_unauth.assert_not_called()
        assert mock_st.session_state["authenticated"] is False
        assert mock_st.session_state["access_token"] is None
        assert mock_st.session_state["user"] is None
        assert mock_st.session_state["_dev_auto_login_disabled"] is True
