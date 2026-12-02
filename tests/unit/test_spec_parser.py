"""Unit tests for src.api.spec_parser — OpenAPI spec parsing.

Zero Cursor tokens consumed — pure Python unit tests.
"""

import json
from pathlib import Path
import pytest

from src.api.spec_parser import (
    load_spec,
    resolve_refs,
    strip_prose,
    list_endpoints,
    slice_by_tag,
    slice_by_endpoint,
    detect_version,
    analyze_spec,
    SpecParseError,
    _resolve_ref,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_spec():
    """A minimal OpenAPI 3.0 spec with components, paths, tags, and auth."""
    return {
        "openapi": "3.0.0",
        "info": {"title": "Test API", "version": "1.0.0"},
        "servers": [{"url": "http://localhost:8123"}],
        "components": {
            "schemas": {
                "User": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "name": {"type": "string"},
                        "email": {"type": "string"},
                    },
                    "required": ["id", "name"],
                },
                "Error": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "integer"},
                        "message": {"type": "string"},
                    },
                },
            },
            "securitySchemes": {
                "ApiKeyAuth": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-API-Key",
                },
                "BearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                },
            },
        },
        "security": [{"ApiKeyAuth": []}],
        "paths": {
            "/health": {
                "get": {
                    "operationId": "getHealth",
                    "tags": ["health"],
                    "summary": "Health check",
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/User"}
                                }
                            },
                        }
                    },
                }
            },
            "/users": {
                "get": {
                    "operationId": "listUsers",
                    "tags": ["users"],
                    "summary": "List users",
                    "parameters": [
                        {
                            "name": "limit",
                            "in": "query",
                            "schema": {"type": "integer"},
                            "required": False,
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "List of users",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "$ref": "#/components/schemas/User"
                                    }
                                }
                            },
                        },
                        "400": {
                            "description": "Bad request",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Error"}
                                }
                            },
                        },
                    },
                    "security": [{"BearerAuth": []}],
                },
                "post": {
                    "operationId": "createUser",
                    "tags": ["users"],
                    "summary": "Create user",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/User"}
                            }
                        },
                    },
                    "responses": {
                        "201": {
                            "description": "Created",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/User"}
                                }
                            },
                        },
                        "400": {
                            "description": "Bad request",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Error"}
                                }
                            },
                        },
                    },
                },
            },
            "/users/{user_id}": {
                "get": {
                    "operationId": "getUser",
                    "tags": ["users"],
                    "parameters": [
                        {
                            "name": "user_id",
                            "in": "path",
                            "schema": {"type": "integer"},
                            "required": True,
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "User object",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/User"}
                                }
                            },
                        },
                        "404": {
                            "description": "Not found",
                        },
                    },
                },
            },
        },
    }


@pytest.fixture
def tmp_spec_file(tmp_path):
    """Create a temp OpenAPI spec file and return its path."""
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "Temp API", "version": "1.0"},
        "paths": {
            "/items": {
                "get": {
                    "operationId": "listItems",
                    "tags": ["items"],
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }
    p = tmp_path / "temp_spec.yaml"
    p.write_text(json.dumps(spec), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# load_spec
# ---------------------------------------------------------------------------
def test_load_spec_valid_yaml(tmp_spec_file):
    """Loading a valid YAML spec returns a dict."""
    spec = load_spec(tmp_spec_file)
    assert spec["openapi"] == "3.0.0"
    assert spec["info"]["title"] == "Temp API"


def test_load_spec_nonexistent_file_raises():
    """Loading a missing file raises SpecParseError."""
    with pytest.raises(SpecParseError, match="not found"):
        load_spec("/nonexistent/path.yaml")


def test_load_spec_invalid_yaml_raises(tmp_path):
    """Loading invalid YAML raises SpecParseError."""
    p = tmp_path / "bad.yaml"
    p.write_text("not: valid: yaml: [:", encoding="utf-8")
    with pytest.raises(SpecParseError):
        load_spec(p)


def test_load_spec_not_openapi_raises(tmp_path):
    """Loading a non-OpenAPI file raises SpecParseError."""
    p = tmp_path / "not_openapi.yaml"
    p.write_text("hello: world", encoding="utf-8")
    with pytest.raises(SpecParseError, match="not a valid OpenAPI"):
        load_spec(p)


# ---------------------------------------------------------------------------
# detect_version
# ---------------------------------------------------------------------------
def test_detect_version_openapi3():
    """Detect OpenAPI 3.x."""
    spec = {"openapi": "3.0.0", "info": {}, "paths": {}}
    assert detect_version(spec) == "openapi3"


def test_detect_version_swagger2():
    """Detect Swagger 2.0."""
    spec = {"swagger": "2.0", "info": {}, "paths": {}}
    assert detect_version(spec) == "swagger2"


def test_detect_version_unknown_raises():
    """Unknown version raises SpecParseError."""
    spec = {"info": {}, "paths": {}}
    with pytest.raises(SpecParseError, match="Unsupported spec version"):
        detect_version(spec)


# ---------------------------------------------------------------------------
# resolve_refs
# ---------------------------------------------------------------------------
def test_resolve_refs_simple(sample_spec):
    """Resolving a $ref pointer returns the referenced node."""
    spec = {"components": {"schemas": {"User": {"type": "object"}}}}
    result = _resolve_ref("#/components/schemas/User", spec)
    assert result == {"type": "object"}


def test_resolve_refs_invalid_raises():
    """Resolving an external $ref raises SpecParseError."""
    spec = {}
    with pytest.raises(SpecParseError, match="Only internal"):
        _resolve_ref("http://example.com/schema", spec)


def test_resolve_refs_missing_raises(sample_spec):
    """Resolving a missing $ref raises SpecParseError."""
    with pytest.raises(SpecParseError, match="Unresolvable"):
        _resolve_ref("#/components/schemas/NonExistent", sample_spec)


# ---------------------------------------------------------------------------
# strip_prose
# ---------------------------------------------------------------------------
def test_strip_prose_removes_description():
    """Removing description fields strips them from the spec."""
    spec = {
        "info": {"title": "T", "description": "secret"},
        "paths": {
            "/x": {
                "get": {
                    "summary": "op",
                    "description": "hidden",
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    result = strip_prose(spec)
    assert "description" not in result["info"]
    assert "description" not in result["paths"]["/x"]["get"]
    assert "summary" not in result["paths"]["/x"]["get"]


def test_strip_prose_removes_examples():
    """Removing example fields strips them."""
    spec = {
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {"type": "object"},
                                    "example": {"foo": "bar"},
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    result = strip_prose(spec)
    assert "example" not in result["paths"]["/x"]["get"]["responses"]["200"]["content"]["application/json"]


# ---------------------------------------------------------------------------
# list_endpoints
# ---------------------------------------------------------------------------
def test_list_endpoints_counts(sample_spec):
    """Listing endpoints returns all defined endpoints."""
    eps = list_endpoints(sample_spec)
    methods_paths = [(e["method"], e["path"]) for e in eps]
    assert ("GET", "/health") in methods_paths
    assert ("GET", "/users") in methods_paths
    assert ("POST", "/users") in methods_paths
    assert ("GET", "/users/{user_id}") in methods_paths


def test_list_endpoints_has_tags(sample_spec):
    """Endpoints include their tags."""
    eps = list_endpoints(sample_spec)
    users_get = [e for e in eps if e["path"] == "/users" and e["method"] == "GET"][0]
    assert "users" in users_get["tags"]


def test_list_endpoints_has_auth(sample_spec):
    """Endpoints include auth info."""
    eps = list_endpoints(sample_spec)
    users_get = [e for e in eps if e["path"] == "/users" and e["method"] == "GET"][0]
    auth_types = [a.lower() for a in users_get["auth"]]
    assert "http" in auth_types  # Bearer auth type in OpenAPI 3 is "http"


def test_list_endpoints_empty():
    """Empty spec returns no endpoints."""
    spec = {"openapi": "3.0.0", "info": {}, "paths": {}}
    assert list_endpoints(spec) == []


# ---------------------------------------------------------------------------
# slice_by_tag
# ---------------------------------------------------------------------------
def test_slice_by_tag(sample_spec):
    """Slicing by tag returns only matching endpoints."""
    sliced = slice_by_tag(sample_spec, "users")
    paths = list(sliced["paths"].keys())
    assert "/users" in paths
    assert "/users/{user_id}" in paths
    assert "/health" not in paths


def test_slice_by_tag_no_match(sample_spec):
    """Slicing by nonexistent tag returns empty paths."""
    sliced = slice_by_tag(sample_spec, "nonexistent")
    assert sliced["paths"] == {}


# ---------------------------------------------------------------------------
# slice_by_endpoint
# ---------------------------------------------------------------------------
def test_slice_by_endpoint(sample_spec):
    """Slicing by endpoint returns only that operation."""
    sliced = slice_by_endpoint(sample_spec, "/users", "get")
    assert "/users" in sliced["paths"]
    assert "get" in sliced["paths"]["/users"]
    assert "post" not in sliced["paths"]["/users"]


def test_slice_by_endpoint_not_found(sample_spec):
    """Slicing by nonexistent endpoint returns None."""
    assert slice_by_endpoint(sample_spec, "/nonexistent", "get") is None


# ---------------------------------------------------------------------------
# analyze_spec
# ---------------------------------------------------------------------------
def test_analyze_spec(sample_spec):
    """Analyzing a spec returns summary info."""
    result = analyze_spec(sample_spec)
    assert result["version"] == "openapi3"
    assert result["endpoint_count"] == 4
    assert "users" in result["tags"]
    assert "health" in result["tags"]
    assert len(result["endpoints"]) == 4


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
