"""Ensure secrets are redacted from logs."""

from meal_planning.logging_utils import redact_secrets, safe_token_summary


def test_redact_bearer_token() -> None:
    text = "Authorization: Bearer super-secret-token-value"
    assert "super-secret-token-value" not in redact_secrets(text)
    assert "[REDACTED]" in redact_secrets(text)


def test_redact_access_token_jsonish() -> None:
    text = '{"access_token": "abc123xyz", "refresh_token": "rrr999"}'
    redacted = redact_secrets(text)
    assert "abc123xyz" not in redacted
    assert "rrr999" not in redacted


def test_redact_basic_authorization_value() -> None:
    text = "Authorization: Basic Y2xpZW50OnNlY3JldA=="
    redacted = redact_secrets(text)
    assert "Y2xpZW50OnNlY3JldA==" not in redacted
    assert "[REDACTED]" in redacted


def test_safe_token_summary_never_includes_full_token() -> None:
    summary = safe_token_summary(
        {
            "access_token": "abcdefghijklmnopqrstuvwxyz",
            "refresh_token": "refresh-value",
            "expires_in": 1800,
            "scope": "product.compact",
            "token_type": "bearer",
        }
    )
    assert summary["has_access_token"] is True
    assert summary["has_refresh_token"] is True
    assert "abcdefghijklmnopqrstuvwxyz" not in str(summary)
    assert "abcdef" not in str(summary)
    assert "refresh-value" not in str(summary)
    assert "access_token_prefix" not in summary
