"""Core Pydantic data contracts for the QE agent.

Defines TestCase, ExecutionResult, and FailureAnalysis as strict
versioned schemas enforced across all module boundaries.
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class TestCase(BaseModel):
    """A single contract-enforced API test scenario."""

    model_config = ConfigDict(extra="forbid")

    test_id: str = Field(..., description="Unique test identifier")
    endpoint: str = Field(..., description="Target API path (e.g. /users)")
    method: str = Field(..., description="HTTP method (GET, POST, PUT, PATCH, DELETE)")
    headers: dict[str, str] = Field(default_factory=dict, description="Request headers")
    query_params: dict[str, str] = Field(default_factory=dict, description="Query parameters")
    payload: Optional[Any] = Field(None, description="Request body payload")
    expected_status: int = Field(..., description="Expected HTTP status code")
    expected_schema: Optional[dict[str, Any]] = Field(None, description="Expected JSON schema of response")
    scenario_category: str = Field(..., description="positive | negative | boundary | auth | schema")
    created_at: datetime = Field(default_factory=datetime.utcnow)


class ExecutionResult(BaseModel):
    """Deterministic execution outcome for a single TestCase."""

    model_config = ConfigDict(extra="forbid")

    test_id: str = Field(..., description="Reference to source TestCase ID")
    endpoint: str = Field(..., description="Executed endpoint")
    method: str = Field(..., description="Executed HTTP method")
    status: str = Field(..., description="PASSED | FAILED | SKIPPED | ERRORED")
    actual_status_code: Optional[int] = Field(None, description="Observed HTTP status code")
    latency_ms: float = Field(0.0, description="Round-trip latency in milliseconds")
    schema_errors: list[str] = Field(default_factory=list, description="JSON schema validation errors")
    request_snapshot: Optional[dict[str, Any]] = Field(None, description="Redacted request snapshot")
    response_snapshot: Optional[dict[str, Any]] = Field(None, description="Redacted response snapshot")
    executed_at: datetime = Field(default_factory=datetime.utcnow)


class FailureAnalysis(BaseModel):
    """AI root-cause triage for a failed ExecutionResult."""

    model_config = ConfigDict(extra="forbid")

    test_id: str = Field(..., description="Reference to failed TestCase ID")
    failure_category: str = Field(..., description="Application Bug | Contract/Schema Mismatch | Auth/Permission Error | Test Data / State Dependency | Environment/Timeout")
    root_cause_hypothesis: str = Field(..., description="Concise root-cause hypothesis")
    confidence_level: float = Field(..., ge=0.0, le=1.0, description="Confidence in hypothesis (0.0-1.0)")
    recommended_fix: str = Field(..., description="Recommended fix or repro step")
    analyzed_at: datetime = Field(default_factory=datetime.utcnow)
