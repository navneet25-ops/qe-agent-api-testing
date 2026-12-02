"""OpenAPI/Swagger deterministic pre-processor.

Parses, dereferences ``$ref`` pointers, strips non-functional prose, and slices
specifications by endpoint path or OpenAPI tag before any LLM invocation.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import yaml


class SpecParseError(Exception):
    """Raised when an OpenAPI/Swagger spec cannot be parsed or resolved."""


def load_spec(path: str | Path) -> dict[str, Any]:
    """Load an OpenAPI 3.x or Swagger 2.0 spec from a JSON or YAML file."""
    path = Path(path)
    if not path.exists():
        raise SpecParseError(f"Spec file not found: {path}")
    text = path.read_text(encoding="utf-8")
    try:
        if path.suffix.lower() in {".json"}:
            spec = json.loads(text)
        else:
            spec = yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001
        raise SpecParseError(f"Failed to parse spec {path}: {exc}") from exc
    if not isinstance(spec, dict) or "swagger" not in spec and "openapi" not in spec:
        raise SpecParseError(f"File {path} is not a valid OpenAPI/Swagger spec")
    return spec


def detect_version(spec: dict[str, Any]) -> str:
    """Return 'openapi3' or 'swagger2' based on the spec root keys."""
    if spec.get("openapi", "").startswith("3"):
        return "openapi3"
    if spec.get("swagger", "").startswith("2"):
        return "swagger2"
    raise SpecParseError("Unsupported spec version: missing openapi/swagger field")


def _resolve_ref(ref: str, spec: dict[str, Any]) -> Any:
    """Resolve a single internal $ref like '#/components/schemas/UserOut'."""
    if not ref.startswith("#/"):
        raise SpecParseError(f"Only internal $ref pointers are supported, got: {ref}")
    parts = ref.lstrip("#/").split("/")
    node: Any = spec
    for part in parts:
        if not isinstance(node, dict) or part not in node:
            raise SpecParseError(f"Unresolvable $ref: {ref}")
        node = node[part]
    return copy.deepcopy(node)


def resolve_refs(spec: dict[str, Any]) -> dict[str, Any]:
    """Recursively resolve all internal ``$ref`` pointers in the spec."""
    spec = copy.deepcopy(spec)

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node and len(node) == 1:
                return walk(_resolve_ref(node["$ref"], spec))
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(spec)


def strip_prose(spec: dict[str, Any]) -> dict[str, Any]:
    """Remove non-functional prose fields to shrink prompt footprint.

    Strips ``description``, ``externalDocs``, ``summary`` (when verbose), and
    large inline ``examples`` / ``example`` values while preserving structure
    needed for test generation and validation.
    """
    spec = copy.deepcopy(spec)

    def walk(node: Any, depth: int = 0) -> Any:
        if isinstance(node, dict):
            cleaned: dict[str, Any] = {}
            for key, value in node.items():
                if key in {"description", "externalDocs", "summary"}:
                    continue
                if key in {"example", "examples"}:
                    continue
                cleaned[key] = walk(value, depth + 1)
            return cleaned
        if isinstance(node, list):
            return [walk(v, depth + 1) for v in node]
        return node

    return walk(spec)


def _components(spec: dict[str, Any], version: str) -> dict[str, Any]:
    if version == "openapi3":
        return spec.get("components", {}).get("schemas", {})
    return spec.get("definitions", {})


def list_endpoints(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """List all endpoints with method, path, tags, params, body schema, auth, responses."""
    version = detect_version(spec)
    paths = spec.get("paths", {})
    components_schemas = _components(spec, version)
    security_schemes = _security_schemes(spec, version)
    global_security = spec.get("security", [])

    endpoints: list[dict[str, Any]] = []
    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        path_params = path_item.get("parameters", [])
        for method in ("get", "post", "put", "patch", "delete", "head", "options"):
            op = path_item.get(method)
            if not isinstance(op, dict):
                continue
            parameters = _merge_parameters(path_params, op.get("parameters", []))
            request_body = _extract_request_body(op, components_schemas)
            responses = _extract_responses(op, components_schemas)
            auth = _resolve_auth(op, global_security, security_schemes)
            endpoints.append(
                {
                    "method": method.upper(),
                    "path": path,
                    "tags": op.get("tags", []),
                    "operation_id": op.get("operationId"),
                    "parameters": parameters,
                    "request_body": request_body,
                    "responses": responses,
                    "auth": auth,
                }
            )
    return endpoints


def _security_schemes(spec: dict[str, Any], version: str) -> dict[str, Any]:
    if version == "openapi3":
        return spec.get("components", {}).get("securitySchemes", {})
    return spec.get("securityDefinitions", {})


def _merge_parameters(path_params: list[Any], op_params: list[Any]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for param in list(path_params) + list(op_params):
        if not isinstance(param, dict):
            continue
        if "$ref" in param:
            continue  # already resolved upstream
        key = (param.get("in", ""), param.get("name", ""))
        if key in seen:
            continue
        seen.add(key)
        cleaned = {k: v for k, v in param.items() if k not in {"description", "example", "examples"}}
        merged.append(cleaned)
    return merged


def _extract_request_body(op: dict[str, Any], components_schemas: dict[str, Any]) -> dict[str, Any] | None:
    body = op.get("requestBody")
    if not isinstance(body, dict):
        return None
    content = body.get("content", {})
    json_media = content.get("application/json", {})
    schema = json_media.get("schema")
    if schema and "$ref" in schema:
        schema = _resolve_ref(schema["$ref"], {"components": {"schemas": components_schemas}})
    return {
        "required": body.get("required", False),
        "schema": schema,
    }


def _extract_responses(op: dict[str, Any], components_schemas: dict[str, Any]) -> dict[str, Any]:
    responses: dict[str, Any] = {}
    for code, resp in (op.get("responses") or {}).items():
        if not isinstance(resp, dict):
            continue
        content = resp.get("content", {})
        json_media = content.get("application/json", {})
        schema = json_media.get("schema")
        if schema and "$ref" in schema:
            schema = _resolve_ref(schema["$ref"], {"components": {"schemas": components_schemas}})
        responses[code] = {
            "schema": schema,
            "headers": resp.get("headers", {}),
        }
    return responses


def _resolve_auth(op: dict[str, Any], global_security: list[Any], security_schemes: dict[str, Any]) -> list[str]:
    security = op.get("security", global_security)
    schemes: list[str] = []
    for req in security:
        if not isinstance(req, dict):
            continue
        for name in req:
            scheme = security_schemes.get(name, {})
            schemes.append(scheme.get("type", name))
    return schemes


def slice_by_tag(spec: dict[str, Any], tag: str) -> dict[str, Any]:
    """Return a copy of the spec containing only endpoints tagged with ``tag``."""
    version = detect_version(spec)
    sliced = {
        "openapi": spec.get("openapi") or spec.get("swagger"),
        "info": spec.get("info", {}),
        "paths": {},
    }
    if version == "openapi3":
        sliced["components"] = spec.get("components", {})
    else:
        sliced["definitions"] = spec.get("definitions", {})
        sliced["securityDefinitions"] = spec.get("securityDefinitions", {})

    for path, path_item in (spec.get("paths") or {}).items():
        if not isinstance(path_item, dict):
            continue
        new_path_item: dict[str, Any] = {}
        for method in ("get", "post", "put", "patch", "delete", "head", "options"):
            op = path_item.get(method)
            if isinstance(op, dict) and tag in op.get("tags", []):
                new_path_item[method] = op
        if new_path_item:
            sliced["paths"][path] = new_path_item
    return sliced


def slice_by_endpoint(spec: dict[str, Any], path: str, method: str) -> dict[str, Any] | None:
    """Return a copy of the spec containing only the single endpoint (path, method)."""
    version = detect_version(spec)
    paths = spec.get("paths", {})
    if path not in paths:
        return None
    path_item = paths[path]
    op = path_item.get(method.lower())
    if not isinstance(op, dict):
        return None
    sliced = {
        "openapi": spec.get("openapi") or spec.get("swagger"),
        "info": spec.get("info", {}),
        "paths": {path: {method.lower(): op}},
    }
    if version == "openapi3":
        sliced["components"] = spec.get("components", {})
    else:
        sliced["definitions"] = spec.get("definitions", {})
        sliced["securityDefinitions"] = spec.get("securityDefinitions", {})
    return sliced


def analyze_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """High-level summary: version, endpoint count, tags, auth schemes used."""
    version = detect_version(spec)
    endpoints = list_endpoints(spec)
    tags: set[str] = set()
    for ep in endpoints:
        tags.update(ep["tags"])
    return {
        "version": version,
        "endpoint_count": len(endpoints),
        "tags": sorted(tags),
        "endpoints": endpoints,
    }
