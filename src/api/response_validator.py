"""Deterministic API response validator.

Validates HTTP response status codes and JSON bodies against expected
OpenAPI response schemas using the `jsonschema` library.

No AI is involved here — purely deterministic Python validation.
"""

from __future__ import annotations

from typing import Any

import jsonschema


class ResponseValidator:
    """Validates an HTTP response against expected status code and JSON schema."""

    def validate(
        self,
        *,
        expected_status: int,
        actual_status: int,
        response_body: Any,
        expected_schema: dict[str, Any] | None,
        content_type: str | None = None,
    ) -> tuple[bool, list[str]]:
        """Validate a response.

        Returns
        -------
        (passed, errors)
            ``passed`` is True when status matches and (if a schema is given)
            the body conforms to it. ``errors`` is a list of human-readable
            error strings (empty when passed).
        """
        errors: list[str] = []

        # 1. Status code assertion
        if actual_status != expected_status:
            errors.append(
                f"Expected status {expected_status}, got {actual_status}"
            )

        # 2. JSON Schema validation (only when a schema is provided and body is JSON)
        if expected_schema is not None:
            if content_type and "application/json" in content_type:
                if response_body is None:
                    errors.append("Response body is not valid JSON")
                else:
                    try:
                        jsonschema.validate(instance=response_body, schema=expected_schema)
                    except jsonschema.ValidationError as exc:
                        errors.append(
                            f"Schema validation failed: {exc.message}"
                            + (f" at path '{list(exc.path)}'" if list(exc.path) else "")
                        )
                    except Exception as exc:
                        # $ref references that cannot be resolved without a full
                        # resolver context (e.g. #/components/schemas/UserOut).
                        errors.append(f"Schema validation error: {exc}")
            else:
                # Schema provided but response is not JSON — cannot validate.
                errors.append(
                    "Expected JSON response but content-type is not application/json"
                )

        passed = len(errors) == 0
        return passed, errors

    def validate_status_only(
        self,
        *,
        expected_status: int,
        actual_status: int,
    ) -> tuple[bool, list[str]]:
        """Validate only the HTTP status code (no schema check)."""
        errors: list[str] = []
        if actual_status != expected_status:
            errors.append(
                f"Expected status {expected_status}, got {actual_status}"
            )
        return len(errors) == 0, errors
