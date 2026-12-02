"""Unit tests for src.api.response_validator.ResponseValidator."""

import pytest

from src.api.response_validator import ResponseValidator


class TestResponseValidator:
    def test_status_match_only(self):
        """Matching status codes return (True, [])."""
        validator = ResponseValidator()
        passed, errors = validator.validate_status_only(expected_status=200, actual_status=200)
        assert passed is True
        assert errors == []

    def test_status_mismatch(self):
        """Mismatched status codes return (False, [error])."""
        validator = ResponseValidator()
        passed, errors = validator.validate_status_only(expected_status=200, actual_status=404)
        assert passed is False
        assert len(errors) == 1
        assert "200" in errors[0]
        assert "404" in errors[0]

    def test_valid_object_schema(self):
        """A valid object body passes schema validation."""
        validator = ResponseValidator()
        schema = {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "name": {"type": "string"},
            },
            "required": ["id", "name"],
        }
        body = {"id": 1, "name": "Alice"}
        passed, errors = validator.validate(
            expected_status=200,
            actual_status=200,
            response_body=body,
            expected_schema=schema,
            content_type="application/json",
        )
        assert passed is True
        assert errors == []

    def test_missing_required_field(self):
        """Missing a required field fails schema validation."""
        validator = ResponseValidator()
        schema = {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "name": {"type": "string"},
            },
            "required": ["id", "name"],
        }
        body = {"id": 1}  # missing "name"
        passed, errors = validator.validate(
            expected_status=200,
            actual_status=200,
            response_body=body,
            expected_schema=schema,
            content_type="application/json",
        )
        assert passed is False
        assert len(errors) > 0
        assert "name" in errors[0] or "required" in errors[0].lower()

    def test_wrong_type_fails(self):
        """Wrong field type fails schema validation."""
        validator = ResponseValidator()
        schema = {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
            },
            "required": ["id"],
        }
        body = {"id": "not_an_integer"}
        passed, errors = validator.validate(
            expected_status=200,
            actual_status=200,
            response_body=body,
            expected_schema=schema,
            content_type="application/json",
        )
        assert passed is False
        assert len(errors) > 0

    def test_array_schema(self):
        """A valid array body passes schema validation."""
        validator = ResponseValidator()
        schema = {
            "type": "array",
            "items": {"type": "object"},
        }
        body = [{"id": 1}, {"id": 2}]
        passed, errors = validator.validate(
            expected_status=200,
            actual_status=200,
            response_body=body,
            expected_schema=schema,
            content_type="application/json",
        )
        assert passed is True
        assert errors == []

    def test_status_mismatch_overrides_schema_pass(self):
        """Status mismatch fails even when schema is valid."""
        validator = ResponseValidator()
        schema = {"type": "object", "properties": {"id": {"type": "integer"}}}
        body = {"id": 1}
        passed, errors = validator.validate(
            expected_status=201,
            actual_status=200,
            response_body=body,
            expected_schema=schema,
            content_type="application/json",
        )
        assert passed is False
        assert any("201" in e and "200" in e for e in errors)

    def test_none_schema_skips_validation(self):
        """No expected schema means only status is checked."""
        validator = ResponseValidator()
        passed, errors = validator.validate(
            expected_status=200,
            actual_status=200,
            response_body={"anything": "goes"},
            expected_schema=None,
            content_type="application/json",
        )
        assert passed is True
        assert errors == []

    def test_non_json_content_type_with_schema(self):
        """Schema provided but non-JSON content-type fails."""
        validator = ResponseValidator()
        schema = {"type": "object"}
        passed, errors = validator.validate(
            expected_status=200,
            actual_status=200,
            response_body="plain text",
            expected_schema=schema,
            content_type="text/plain",
        )
        assert passed is False
        assert len(errors) > 0

    def test_invalid_json_body(self):
        """Invalid JSON body (None) fails when schema expects object."""
        validator = ResponseValidator()
        schema = {"type": "object"}
        passed, errors = validator.validate(
            expected_status=200,
            actual_status=200,
            response_body=None,
            expected_schema=schema,
            content_type="application/json",
        )
        assert passed is False
        assert any("not valid JSON" in e for e in errors)

    def test_status_and_schema_both_fail(self):
        """Both status mismatch and schema errors are reported."""
        validator = ResponseValidator()
        schema = {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        }
        body = {}  # missing "name"
        passed, errors = validator.validate(
            expected_status=201,
            actual_status=400,
            response_body=body,
            expected_schema=schema,
            content_type="application/json",
        )
        assert passed is False
        assert len(errors) >= 2  # status error + schema error

    def test_unresolvable_ref_is_reported_not_crash(self):
        """A $ref that cannot be resolved is reported as an error, not a crash."""
        validator = ResponseValidator()
        schema = {
            "type": "array",
            "items": {"$ref": "#/components/schemas/UserOut"},
        }
        body = [{"id": 1, "name": "Alice"}]
        passed, errors = validator.validate(
            expected_status=200,
            actual_status=200,
            response_body=body,
            expected_schema=schema,
            content_type="application/json",
        )
        # Unresolvable $ref is reported as a schema error but does not crash.
        assert passed is False
        assert len(errors) > 0
        assert any("Schema validation error" in e for e in errors)
