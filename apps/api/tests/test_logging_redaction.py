from app.core.logging import _redact_event_dict


def test_logging_redaction_covers_nested_provider_tokens_and_authorization_codes() -> None:
    event = {
        "event": "provider_sync",
        "provider": "google_drive",
        "context": {
            "access_token": "access-secret",
            "items": [{"refresh_token": "refresh-secret", "name": "safe"}],
        },
        "authorization_code": "oauth-secret",
    }

    redacted = _redact_event_dict(None, "info", event)

    assert redacted["context"]["access_token"] == "[REDACTED]"
    assert redacted["context"]["items"][0]["refresh_token"] == "[REDACTED]"
    assert redacted["context"]["items"][0]["name"] == "safe"
    assert redacted["authorization_code"] == "[REDACTED]"
