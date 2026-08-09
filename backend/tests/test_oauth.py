"""OAuth flow unit tests with mocked Kroger endpoints."""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from meal_planning.kroger.client import KrogerClient
from meal_planning.kroger.errors import KrogerAuthError
from meal_planning.kroger.models import OAuthState
from meal_planning.kroger.service import KrogerService


def test_build_authorization_url_includes_pkce(client: KrogerClient) -> None:
    verifier, challenge = client.generate_pkce_pair()
    state = client.generate_state()
    url = client.build_authorization_url(
        scope="cart.basic:write profile.compact product.compact",
        state=state,
        code_challenge=challenge,
    )
    assert "/v1/connect/oauth2/authorize" in url
    assert "response_type=code" in url
    assert "code_challenge=" in url
    assert "code_challenge_method=S256" in url
    assert "client_id=test-client-id" in url
    assert "scope=" in url
    # Secrets must not appear in authorize URL
    assert "test-client-secret" not in url
    assert verifier  # generated
    assert len(challenge) > 10


def test_exchange_authorization_code(
    client: KrogerClient, mock_api: respx.MockRouter
) -> None:
    mock_api.post("/v1/connect/oauth2/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "user-access",
                "refresh_token": "user-refresh",
                "token_type": "bearer",
                "expires_in": 1800,
                "scope": "cart.basic:write profile.compact product.compact",
            },
        )
    )
    token = client.exchange_authorization_code(
        code="auth-code", code_verifier="verifier"
    )
    assert token.access_token == "user-access"
    assert token.refresh_token == "user-refresh"
    assert client.user_authenticated()


def test_oauth_state_mismatch(service: KrogerService) -> None:
    service.begin_oauth()
    with pytest.raises(KrogerAuthError, match="state mismatch"):
        service.complete_oauth(code="x", state="wrong-state")


def test_oauth_happy_path(service: KrogerService, mock_api: respx.MockRouter) -> None:
    started = service.begin_oauth()
    assert "authorization_url" in started
    mock_api.post("/v1/connect/oauth2/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "user-access",
                "refresh_token": "user-refresh",
                "token_type": "bearer",
                "expires_in": 1800,
                "scope": "cart.basic:write",
            },
        )
    )
    token = service.complete_oauth(code="good-code", state=started["state"])
    assert token.access_token == "user-access"
    status = service.status()
    assert status["user_authenticated"] is True


def test_oauth_state_file_is_mode_600(service: KrogerService) -> None:
    service.begin_oauth()
    path = service._oauth_state_path
    assert path.exists()
    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600


def test_oauth_state_expiration(service: KrogerService) -> None:
    service.begin_oauth()
    # Simulate elapsed TTL on disk
    ttl = service.settings.oauth_state_ttl_seconds
    expired = OAuthState(
        state="stale",
        code_verifier="verifier",
        created_at=datetime.now(UTC) - timedelta(seconds=ttl + 5),
    )
    service._persist_oauth_state(expired)
    service._pending_oauth = None
    assert service._load_oauth_state() is None
    assert not service._oauth_state_path.exists()

    with pytest.raises(KrogerAuthError, match="pending OAuth state"):
        service.complete_oauth(code="x", state="stale")
