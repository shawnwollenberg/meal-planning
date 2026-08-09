"""Low-level HTTP client for the Kroger Public API.

Does not log Authorization headers, tokens, or client secrets.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from typing import Any
from urllib.parse import urlencode

import httpx

from meal_planning.kroger.errors import (
    KrogerAPIError,
    KrogerAuthError,
    KrogerConfigError,
    KrogerRateLimitError,
)
from meal_planning.kroger.models import TokenSet
from meal_planning.kroger.token_store import TokenStore
from meal_planning.logging_utils import safe_token_summary

logger = logging.getLogger(__name__)

CLIENT_TOKEN_NAME = "client_product.compact"
USER_TOKEN_NAME = "user"


class KrogerClient:
    """Thin transport wrapper around Kroger REST endpoints."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        base_url: str = "https://api.kroger.com",
        token_store: TokenStore | None = None,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not client_id or not client_secret:
            raise KrogerConfigError(
                "KROGER_CLIENT_ID and KROGER_CLIENT_SECRET are required"
            )
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.base_url = base_url.rstrip("/")
        self.token_store = token_store
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            headers={"Accept": "application/json"},
        )
        self._client_token: TokenSet | None = None
        self._user_token: TokenSet | None = None

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> KrogerClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    # ------------------------------------------------------------------ OAuth

    def build_authorization_url(
        self,
        *,
        scope: str,
        state: str,
        code_challenge: str,
        code_challenge_method: str = "S256",
        banner: str | None = None,
    ) -> str:
        params: dict[str, str] = {
            "scope": scope,
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": code_challenge_method,
        }
        if banner:
            params["banner"] = banner
        return f"{self.base_url}/v1/connect/oauth2/authorize?{urlencode(params)}"

    @staticmethod
    def generate_pkce_pair() -> tuple[str, str]:
        """Return (code_verifier, code_challenge) using S256."""
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        return verifier, challenge

    @staticmethod
    def generate_state() -> str:
        return secrets.token_urlsafe(24)

    def _basic_auth_header(self) -> dict[str, str]:
        raw = f"{self.client_id}:{self.client_secret}".encode()
        encoded = base64.b64encode(raw).decode()
        return {
            "Authorization": f"Basic {encoded}",
            "Content-Type": "application/x-www-form-urlencoded",
        }

    def _request_token(self, data: dict[str, str]) -> TokenSet:
        logger.info(
            "Requesting OAuth token grant_type=%s",
            data.get("grant_type"),
        )
        response = self._http.post(
            "/v1/connect/oauth2/token",
            data=data,
            headers=self._basic_auth_header(),
        )
        if response.status_code >= 400:
            body = self._safe_json(response)
            logger.error(
                "Token request failed status=%s body_keys=%s",
                response.status_code,
                list(body.keys()) if isinstance(body, dict) else type(body).__name__,
            )
            raise KrogerAuthError(
                f"Token request failed with HTTP {response.status_code}: "
                f"{body if isinstance(body, dict) else 'see diagnostics'}"
            )
        payload = response.json()
        token = TokenSet.model_validate(payload)
        logger.info("Token obtained: %s", safe_token_summary(payload))
        return token

    def get_client_credentials_token(self, scope: str = "product.compact") -> TokenSet:
        if self._client_token and not self._client_token.is_expired():
            return self._client_token
        if self.token_store:
            stored = self.token_store.load(CLIENT_TOKEN_NAME)
            if stored and not stored.is_expired():
                self._client_token = stored
                return stored
        token = self._request_token(
            {"grant_type": "client_credentials", "scope": scope}
        )
        self._client_token = token
        if self.token_store:
            self.token_store.save(CLIENT_TOKEN_NAME, token)
        return token

    def exchange_authorization_code(
        self, *, code: str, code_verifier: str
    ) -> TokenSet:
        token = self._request_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "code_verifier": code_verifier,
            }
        )
        self._user_token = token
        if self.token_store:
            self.token_store.save(USER_TOKEN_NAME, token)
        return token

    def refresh_user_token(self, refresh_token: str) -> TokenSet:
        token = self._request_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            }
        )
        # Kroger may or may not rotate refresh tokens; preserve prior if missing.
        if not token.refresh_token:
            token = token.model_copy(update={"refresh_token": refresh_token})
        self._user_token = token
        if self.token_store:
            self.token_store.save(USER_TOKEN_NAME, token)
        return token

    def load_user_token(self) -> TokenSet | None:
        if self._user_token and not self._user_token.is_expired():
            return self._user_token
        if self.token_store:
            stored = self.token_store.load(USER_TOKEN_NAME)
            if stored:
                if stored.is_expired() and stored.refresh_token:
                    try:
                        return self.refresh_user_token(stored.refresh_token)
                    except KrogerAuthError:
                        logger.warning("User token refresh failed; re-auth required")
                        return None
                if not stored.is_expired():
                    self._user_token = stored
                    return stored
        return None

    def set_user_token(self, token: TokenSet) -> None:
        self._user_token = token
        if self.token_store:
            self.token_store.save(USER_TOKEN_NAME, token)

    def clear_user_token(self) -> None:
        self._user_token = None
        if self.token_store:
            self.token_store.delete(USER_TOKEN_NAME)

    def user_authenticated(self) -> bool:
        return self.load_user_token() is not None

    # --------------------------------------------------------------- Requests

    def request(
        self,
        method: str,
        path: str,
        *,
        auth: str = "client",
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        retry_on_401: bool = True,
    ) -> httpx.Response:
        """Make an authenticated request.

        auth: 'client' uses client-credentials token; 'user' uses user token.
        """
        token = self._resolve_token(auth)
        headers = {
            "Authorization": f"Bearer {token.access_token}",
            "Accept": "application/json",
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        logger.info("Kroger %s %s auth=%s", method.upper(), path, auth)
        response = self._http.request(
            method,
            path,
            params=params,
            json=json_body,
            headers=headers,
        )

        if response.status_code == 401 and retry_on_401:
            logger.warning("Received 401 on %s; attempting token recovery", path)
            if auth == "user":
                user = self.load_user_token()
                if user and user.refresh_token:
                    self.refresh_user_token(user.refresh_token)
                    return self.request(
                        method,
                        path,
                        auth=auth,
                        params=params,
                        json_body=json_body,
                        retry_on_401=False,
                    )
                raise KrogerAuthError("User token invalid; re-authorization required")
            # client credentials: force new token
            self._client_token = None
            if self.token_store:
                self.token_store.delete(CLIENT_TOKEN_NAME)
            return self.request(
                method,
                path,
                auth=auth,
                params=params,
                json_body=json_body,
                retry_on_401=False,
            )

        if response.status_code == 429:
            raise KrogerRateLimitError(
                "Kroger rate limit exceeded",
                status_code=429,
                response_body=self._safe_json(response),
                endpoint=path,
                retry_after=response.headers.get("Retry-After"),
            )

        if response.status_code >= 400:
            raise KrogerAPIError(
                f"Kroger API error HTTP {response.status_code} on {path}",
                status_code=response.status_code,
                response_body=self._safe_json(response),
                endpoint=path,
            )

        return response

    def _resolve_token(self, auth: str) -> TokenSet:
        if auth == "user":
            token = self.load_user_token()
            if not token:
                raise KrogerAuthError(
                    "No user token available. Complete OAuth authorization first."
                )
            return token
        return self.get_client_credentials_token()

    @staticmethod
    def _safe_json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except Exception:
            text = response.text
            # Truncate large bodies; still never include auth headers
            return text[:2000] if text else None
