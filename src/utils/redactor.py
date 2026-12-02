"""Credential redaction utilities for QE Agent.

Provides redaction of sensitive values (API keys, authorization tokens,
cookies, secrets) from logs, snapshots, and any diagnostic output.

No secrets are ever logged in plain text.
"""

from __future__ import annotations

import re
from typing import Any


# Header names that contain secrets and should be redacted.
SECRET_HEADERS = frozenset(
    {
        "authorization",
        "x-api-key",
        "cookie",
        "x-auth-token",
        "x-access-token",
        "proxy-authorization",
    }
)

# Common secret key patterns in JSON/object keys.
SECRET_KEYS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "secret",
        "token",
        "apikey",
        "api_key",
        "api-secret",
        "api_secret",
        "client-secret",
        "client_secret",
        "access-token",
        "access_token",
        "refresh-token",
        "refresh_token",
        "client-secret",
        "client_secret",
    }
)

REDACTED_VALUE = "**REDACTED**"


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    """Return a copy of headers with secret values redacted.

    Parameters
    ----------
    headers : dict[str, str]
        HTTP headers dictionary.

    Returns
    -------
    dict[str, str]
        Copy of headers with secret header values replaced by ``**REDACTED**``.
    """
    return {
        k: (REDACTED_VALUE if k.lower() in SECRET_HEADERS else v)
        for k, v in headers.items()
    }


def redact_value(key: str, value: Any) -> Any:
    """Return ``REDACTED_VALUE`` if ``key`` looks like a secret key.

    Parameters
    ----------
    key : str
        The key name to check.
    value : Any
        The value to potentially redact.

    Returns
    -------
    Any
        ``REDACTED_VALUE`` if the key matches a secret pattern, otherwise the
        original value.
    """
    if not isinstance(key, str):
        return value
    key_lower = key.lower()
    if key_lower in SECRET_KEYS or any(s in key_lower for s in SECRET_KEYS):
        return REDACTED_VALUE
    return value


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively redact secret keys from a dict.

    Parameters
    ----------
    data : dict[str, Any]
        The dictionary to redact.

    Returns
    -------
    dict[str, Any]
        A new dict with secret values replaced by ``**REDACTED**``.
    """
    redacted: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            redacted[key] = redact_dict(value)
        elif isinstance(value, list):
            redacted[key] = redact_list(value)
        else:
            redacted[key] = redact_value(key, value)
    return redacted


def redact_list(data: list[Any]) -> list[Any]:
    """Recursively redact secret keys from items in a list.

    Parameters
    ----------
    data : list[Any]
        The list to redact.

    Returns
    -------
    list[Any]
        A new list with secret values replaced by ``**REDACTED**``.
    """
    redacted: list[Any] = []
    for item in data:
        if isinstance(item, dict):
            redacted.append(redact_dict(item))
        elif isinstance(item, list):
            redacted.append(redact_list(item))
        else:
            redacted.append(item)
    return redacted


def redact_text(text: str) -> str:
    """Redact common secret patterns from plain text.

    Redacts Bearer tokens, API keys in query strings, and common
    Authorization header values.

    Parameters
    ----------
    text : str
        The text to redact.

    Returns
    -------
    str
        Redacted text.
    """
    # Redact Bearer tokens in Authorization headers
    text = re.sub(
        r"(?i)authorization:\s*Bearer\s+\S+",
        "Authorization: **REDACTED**",
        text,
    )
    text = re.sub(
        r"(?i)Authorization:\s*\S+",
        "Authorization: **REDACTED**",
        text,
    )
    # Redact API keys in query strings (?api_key=...)
    text = re.sub(
        r"([?&])(api[_-]?key|token|access[_-]?token)=[^&]+",
        r"\1\2=**REDACTED**",
        text,
    )
    # Redact basic auth credentials (user:pass@host)
    text = re.sub(
        r"://[^:@]+:[^:@]+@",
        "://**REDACTED**:**REDACTED**@",
        text,
    )
    return text


def redact_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Redact sensitive data from a request/response snapshot dict.

    Parameters
    ----------
    snapshot : dict[str, Any]
        A request or response snapshot dictionary.

    Returns
    -------
    dict[str, Any]
        A redacted copy of the snapshot.
    """
    if not isinstance(snapshot, dict):
        return snapshot

    redacted: dict[str, Any] = {}
    for key, value in snapshot.items():
        key_lower = key.lower()
        if key_lower in ("headers", "authorization", "x-api-key", "cookie"):
            if isinstance(value, dict):
                redacted[key] = redact_headers(value)
            else:
                redacted[key] = redact_value(key, value)
        elif isinstance(value, dict):
            redacted[key] = redact_dict(value)
        elif isinstance(value, list):
            redacted[key] = redact_list(value)
        else:
            redacted[key] = redact_value(key, value)
    return redacted
