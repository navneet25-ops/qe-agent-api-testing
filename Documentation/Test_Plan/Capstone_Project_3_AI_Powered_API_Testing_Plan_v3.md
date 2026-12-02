# Capstone Project 3: AI-Powered API Testing & Validation Assistant

## 1. Project Overview

**Project type:** Reusable AI-powered Quality Engineering utility  
**Interface:** Python CLI  
**AI integration:** Cursor CLI (`agent` / `cursor-agent` headless mode) with Budget-Aware Model Routing  
**Tool integration:** Model Context Protocol (MCP over `stdio` via `.cursor/mcp.json`)  
**Primary outputs:** Automated batch API test execution, validation reports (JSON, JUnit XML, rich CLI), AI-powered failure triage, and telemetry-verified token/cost summaries.

### Objective

Build a standalone, reusable AI-powered utility that helps QA and engineering teams validate APIs by analyzing OpenAPI/Swagger specifications, generating structured test scenarios, executing batch API requests deterministically, and intelligently triaging failures.

The utility acts as a cost-aware, contract-driven QA assistant rather than a brittle script. Given an OpenAPI/Swagger specification or endpoint filter, the utility will:

1. Deterministically parse, dereference (`$ref`), and slice the API specification per endpoint/tag in Python.
2. Identify positive, negative, boundary, authentication, and schema-validation test scenarios.
3. Generate contract-enforced test cases validated against strict Pydantic schemas using configurable budget-tier models (defaulting to Cursor included/free models).
4. Execute tests in batches via an MCP tool (`execute_test_batch`) to prevent quadratic token growth.
5. Validate actual status codes, headers, and response schemas deterministically in Python.
6. Pass *only* failed test payloads and context to the configured AI model for root-cause analysis and triage.
7. Generate CI/CD-ready execution reports (JSON, JUnit XML, and rich terminal output).
8. Track token consumption (provider-reported or local `tiktoken` fallback) and enforce hard token and USD budget guardrails with automatic free-tier fallback.

---

## 2. Example Use Case

A QA engineer provides an OpenAPI/Swagger specification (YAML or JSON) and selects a budget profile (`free`, `balanced`, `performance`, or a specific `--model`). The utility slices the spec by endpoint/tag and generates structured scenarios covering:

- Valid requests with mandatory and optional fields.
- Missing mandatory fields and null-handling checks.
- Invalid authentication and role/scope authorization boundaries.
- Invalid data types and malformed payloads.
- Boundary-value testing (min/max lengths, numeric limits, empty arrays).
- Unsupported HTTP methods and unexpected status codes.
- Strict JSON Schema validation of response bodies.

It executes the batch against the target sandbox environment, filters out passing assertions, invokes AI triage strictly on failures, and outputs a final execution and cost report.

---

## 3. Core Features and Modules

The project is structured into eight modular, contract-bound components.

### 3.1 API Specification Analyzer (Deterministic Pre-Processor)

**Purpose:** Parse and compress OpenAPI/Swagger specifications in Python before any LLM invocation.

- Support OpenAPI 3.x and Swagger 2.0 in JSON and YAML formats.
- Programmatically resolve internal `$ref` pointers into self-contained endpoint definitions.
- Strip non-functional prose (`description`, `externalDocs`, verbose examples) to prevent context explosion on large specs.
- Slice specifications by endpoint path or OpenAPI tag so the AI agent processes one resource group at a time.
- Extract HTTP methods, path/query/header parameters, request body schemas, authentication schemes, and expected response codes/schemas.

### 3.2 AI Test Case Generator

**Purpose:** Generate diverse, schema-compliant test scenarios using Cursor CLI and the active budget-profile model.

- Generate positive, negative, boundary-value, missing-field, invalid-type, and auth/authz scenarios.
- Focus on stateless/idempotent operations by default, with optional `seed_data` / setup hooks from `config.yaml` to avoid false-positive `404` failures on stateful endpoints.
- Enforce a strict Pydantic `TestCase` contract for all generated outputs.
- Deduplicate identical test scenarios before execution.

### 3.3 MCP Tool Integration (Batch-Oriented `stdio` Server)

**Purpose:** Expose deterministic Python testing capabilities to Cursor CLI via Model Context Protocol over `stdio` (configured in `.cursor/mcp.json` and spawned/torn down cleanly per CLI run).

Exposed MCP tools:

- `get_endpoint_spec`: Retrieve compressed, dereferenced spec for a specific endpoint/tag.
- `list_endpoints`: List available paths, methods, and tags in the specification.
- `execute_test_batch`: Execute an entire list of `TestCase` objects in a single batch call, returning compact pass counts and full request/response details *only* for failed tests (eliminating multi-turn token bloat).
- `validate_response_schema`: Deterministically validate response payloads against OpenAPI response schemas.
- `read_seed_data`: Load pre-configured test data or auth tokens for stateful endpoints.
- `save_execution_report`: Persist structured execution and triage results.

### 3.4 API Test Execution Engine

**Purpose:** Deterministically execute HTTP requests and run fast assertions in Python without burning LLM tokens.

- Execute `GET`, `POST`, `PUT`, `PATCH`, and `DELETE` requests via `HTTPX`.
- Support custom headers, query parameters, path substitution, request payloads, and pre-configured `seed_data` fixtures.
- Handle bearer tokens, API keys, and basic auth injection.
- Perform deterministic assertions on status codes, latency thresholds, and response JSON schemas.
- Capture response time, status, headers, and redacted request/response payloads.
- Enforce configurable request timeouts and bounded network retries.

### 3.5 AI Failure Analyzer

**Purpose:** Provide root-cause triage strictly for failed test cases.

- Receive filtered `ExecutionResult` records where `status == "FAILED"`.
- Compare actual vs. expected status codes, headers, and schema validation errors.
- Categorize failures (`Application Bug`, `Contract/Schema Mismatch`, `Auth/Permission Error`, `Test Data / State Dependency`, or `Environment/Timeout`).
- Support stage-level model routing (e.g., running test generation on the `free` profile while optionally escalating failure triage to a `balanced` model when budget allows).
- Generate actionable root-cause hypotheses and step-by-step debugging recommendations using a strict Pydantic `FailureAnalysis` schema.

### 3.6 Context Engineering, Pydantic Contracts & Structured Output

**Purpose:** Guarantee type safety, reliability, and minimal prompt footprint across module boundaries.

- **Contract-First Data Models (`src/models/contracts.py`):**
  - `TestCase`: ID, endpoint, method, headers, query params, payload, expected status, expected schema, scenario category.
  - `ExecutionResult`: Test ID, pass/fail status, actual status code, latency (ms), schema errors, redacted request/response snapshot.
  - `FailureAnalysis`: Test ID, failure category, root-cause hypothesis, confidence level, recommended fix/repro step.
- Use concise, versioned system prompt templates (`config/prompt_templates/`).
- Validate all Cursor CLI responses through Pydantic with bounded auto-retry (max 2 retries with validation error feedback) on malformed JSON.

### 3.7 Budget-Aware Model Router, Token & Cost Tracker

**Purpose:** Enable flexible model selection based on budget while enforcing strict token/USD caps and transparent telemetry reporting.

- **Tiered Budget Profiles (`config/config.yaml`):**
  - `free` (Default): Uses Cursor's included/free models (`model: "auto"`), `$0.00` marginal cost, `max_tokens_per_run: 15000`.
  - `balanced`: Low-cost fast models (e.g., `gpt-4o-mini` / `gemini-2.5-flash`) with per-1k token pricing for larger OpenAPI specs.
  - `performance`: High-reasoning models (e.g., `claude-3-7-sonnet`) when deeper root-cause reasoning is explicitly funded.
  - `custom`: Direct `--model <name>` override via CLI or `config.yaml`.
- **Stage Overrides & Auto-Downgrade Guardrail:**
  - Allow independent model profiles per pipeline stage (`test_generation` vs. `failure_triage`).
  - Automatically downgrade to the `free` (`auto`) profile mid-run if pre-flight estimates or cumulative spend approach `--budget-usd` or `--max-tokens` thresholds (`auto_downgrade_to_free: true`).
- **Hybrid Token Telemetry:**
  - Extract exact input/output token counts from Cursor CLI's JSON output (`agent -p --output-format json`) when provided (`telemetry_source: "cursor_cli_json"`).
  - Fall back to deterministic local token counting (`tiktoken`) on prompt + MCP tool payloads whenever Cursor's free/`auto` router omits raw token counts (`telemetry_source: "local_tiktoken_estimate"`), explicitly labeling estimated vs. provider-reported metrics.
- **Cost & Caching Controls:**
  - Calculate execution cost dynamically from configurable per-model token rates in `config.yaml`.
  - Cache/avoid duplicate LLM calls for unchanged endpoint specs (`spec_hash` + `prompt_version` + `model`).

### 3.8 Execution Reporting & Deterministic Sandbox

**Purpose:** Deliver CI-ready artifacts and a reliable local target for validation and demos.

- **Reports:**
  - Machine-readable `JSON` report (full execution, triage, active model/profile, and token/cost telemetry).
  - CI/CD-compatible `JUnit XML` report (integrates directly with GitHub Actions, GitLab CI, Jenkins).
  - Rich terminal summary table via `rich` CLI formatting.
  - *(Optional)* Lightweight Jinja2 HTML summary export.
- **Deterministic Sandbox API (`tests/sandbox_api/`):**
  - A self-contained FastAPI mock application featuring intentional, reproducible defects (e.g., unhandled `500` on boundary overflow, missing auth guard on a sensitive route, response schema mismatch) so end-to-end testing and mentor demonstrations never depend on flaky external public APIs.

---

## 4. Proposed System Architecture

The utility uses a hybrid control loop: Python owns specification slicing, deterministic HTTP execution, schema validation, and budget-aware model routing, while Cursor CLI (invoked in headless JSON mode) acts as the reasoning agent communicating with Python tools over an MCP `stdio` server registered via `.cursor/mcp.json`.

```text
QA Engineer / CI Pipeline
    |
    v
Python CLI Orchestrator (Typer + Rich)
(Spec Slicing, Budget & Model Router, Headless Cursor CLI Invocation, Reporting)
    |
    +---> Deterministic Spec Pre-Processor (OpenAPI $ref Resolution & Tag Slicing)
    +---> Budget & Model Router (free | balanced | performance | --model override)
    |
    v
Cursor CLI (`agent -p --output-format json --model <selected_model> --force`)
(Test Scenario Generation & Failure Triage Reasoning)
    |
    v  [MCP over stdio via .cursor/mcp.json - per-run lifecycle]
Python MCP Server
    |
    +---> get_endpoint_spec / list_endpoints (Compressed Spec Tools)
    +---> execute_test_batch (Batch HTTPX Runner + Deterministic JSON Schema Validator)
    +---> read_seed_data (Stateful Fixture Loader)
    +---> save_execution_report (JSON & JUnit XML Exporter)
    |
    v
Target API (Local FastAPI Sandbox / Staging Environment)
    |
    v
Execution Artifacts (JSON Report, JUnit XML, Model Profile, Token & Cost Telemetry)
```

### Optimized Agent Workflow

1. User runs `qe-agent run --spec swagger.yaml --tag users --profile free` (or `--model <name>` / `--budget-usd <cap>`).
2. Python CLI parses the OpenAPI file, resolves `$ref` schemas, strips prose, and slices endpoints.
3. Model Router resolves the active model profile, verifies `.cursor/mcp.json` registration, and checks pre-flight token/cost estimates against configured budgets (auto-downgrading to `free` if needed).
4. CLI spawns Cursor CLI in headless mode (`agent -p --output-format json --model <model> --force`) with the `stdio` MCP server connected.
5. Agent fetches the sliced endpoint contract via `get_endpoint_spec` and generates a deduplicated list of Pydantic-validated `TestCase` objects.
6. Agent invokes `execute_test_batch` **once** per batch; Python executes all HTTP requests via `HTTPX` and validates status codes and response schemas deterministically.
7. `execute_test_batch` returns compact pass metrics alongside full request/response diagnostics **only for failed tests**.
8. Agent (optionally routed to a higher-tier profile if configured under `stage_overrides.failure_triage` and within budget) analyzes failed tests and emits structured `FailureAnalysis` objects.
9. CLI extracts Cursor CLI JSON telemetry (or falls back to `tiktoken` estimation), computes cost from `config.yaml`, and writes JSON + JUnit XML reports.

---

## 5. Technology Stack

| Component | Recommended Technology |
|---|---|
| Programming language | Python 3.11+ |
| AI agent runtime | Cursor CLI (`agent -p --output-format json --force`) |
| AI model routing | Configurable budget profiles (`free` / `auto`, `balanced`, `performance`, or `--model`) |
| Agent tool protocol | Model Context Protocol (MCP over `stdio` via `.cursor/mcp.json`) |
| MCP implementation | Official Python MCP SDK (`mcp`) |
| Token counting fallback | `tiktoken` (local deterministic token estimator when provider telemetry is omitted) |
| Data contracts & validation | Pydantic v2 + `jsonschema` |
| API execution | `HTTPX` (sync/async client with timeout & retry control) |
| OpenAPI parsing | `PyYAML` + custom `$ref` resolver / `openapi-spec-validator` |
| CLI & terminal UI | `Typer` + `Rich` |
| Deterministic sandbox API | `FastAPI` + `Uvicorn` (for local testing & demos) |
| Reporting | JSON, JUnit XML (`junit-xml` / `xml.etree`), Rich CLI |
| Logging & security | Python `logging` with regex/header credential redaction |
| Testing | `Pytest` + `pytest-httpx` |

---

## 6. Proposed Project Folder Structure

```text
ai-qe-api-assistant/
|
|-- .cursor/
|   `-- mcp.json                     # Project-level MCP stdio server registration for Cursor CLI
|
|-- config/
|   |-- config.yaml                  # Budget profiles, model pricing, stage overrides, token/USD caps
|   `-- prompt_templates/
|       |-- test_generation.txt
|       `-- failure_analysis.txt
|
|-- src/
|   |-- models/
|   |   `-- contracts.py             # Core Pydantic models: TestCase, ExecutionResult, FailureAnalysis
|   |
|   |-- cli/
|   |   `-- main.py                  # Typer CLI commands (--profile, --model, --budget-usd) & Rich UI
|   |
|   |-- agent/
|   |   |-- cursor_client.py         # Headless Cursor CLI wrapper, MCP config check & telemetry parser
|   |   |-- model_router.py          # Budget-aware model selector, stage routing & free-tier fallback
|   |   |-- agent_workflow.py        # Orchestration loop & budget checkpoints
|   |   `-- context_manager.py       # Token estimation, spec slicing, truncation safeguards
|   |
|   |-- mcp/
|   |   |-- server.py                # MCP stdio server entrypoint
|   |   `-- tools/
|   |       |-- spec_tools.py        # list_endpoints, get_endpoint_spec
|   |       |-- batch_tools.py       # execute_test_batch, read_seed_data
|   |       `-- report_tools.py      # save_execution_report
|   |
|   |-- api/
|   |   |-- spec_parser.py           # OpenAPI parser, $ref resolver, prose stripper, tag slicer
|   |   |-- request_executor.py      # HTTPX runner with auth injection, retries & seed hooks
|   |   `-- response_validator.py    # Deterministic status code & JSON Schema validator
|   |
|   |-- generator/
|   |   `-- test_generator.py        # Prompt assembly, Pydantic validation, deduplication
|   |
|   |-- analyzer/
|   |   `-- failure_analyzer.py      # Filters failed results & structures AI root-cause triage
|   |
|   |-- tracking/
|   |   |-- token_tracker.py         # Hybrid telemetry (Cursor JSON + tiktoken fallback) & budget caps
|   |   `-- cost_calculator.py       # Profile- & model-aware per-token cost calculation
|   |
|   |-- reporting/
|   |   |-- json_reporter.py         # Full JSON execution, model profile & telemetry report
|   |   `-- junit_reporter.py        # CI/CD JUnit XML report generator
|   |
|   `-- utils/
|       |-- logger.py                # Centralized logging with sensitive header/token redaction
|       |-- exceptions.py            # Custom domain exceptions (BudgetExceeded, SpecParseError, etc.)
|       `-- config_loader.py         # YAML + .env configuration loader
|
|-- tests/
|   |-- sandbox_api/
|   |   |-- app.py                   # Deterministic FastAPI app with intentional edge-case bugs
|   |   `-- openapi.yaml             # Corresponding OpenAPI spec for sandbox & demos
|   |-- unit/
|   |-- integration/
|   `-- fixtures/
|
|-- sample_data/
|   `-- seed_data.yaml               # Optional pre-seeded IDs/tokens for stateful endpoints
|
|-- reports/
|-- .env.example
|-- .gitignore
|-- requirements.txt
|-- pyproject.toml
`-- README.md
```

---

## 7. Implementation Roadmap (4-Week Execution Plan)

### Week 1: Contracts, Spec Pre-Processor & Deterministic Sandbox

- **Phase 1A — Project & Contract Foundation *(Completed)*:** Initialized Python 3.11+ project (`pyproject.toml`, `Typer`, `Rich`, `Pydantic`) and defined `TestCase`, `ExecutionResult`, and `FailureAnalysis` in `src/models/contracts.py`.
- **Phase 1B — Deterministic Sandbox API *(Completed)*:** Built the local FastAPI sandbox (`tests/sandbox_api/app.py`) with seeded endpoints and intentional bugs (e.g., `500` error on integer overflow, missing auth check on an admin route, schema drift).
- **Phase 1C — OpenAPI Pre-Processor & Cursor CLI Spike *(Current Step)*:** Build `spec_parser.py` (`$ref` resolution, prose stripping, tag slicing), configure `.cursor/mcp.json`, and run a verification spike confirming headless Cursor CLI execution (`agent -p --output-format json --model auto --force`), MCP `stdio` tool invocation, and telemetry/fallback extraction.

**Week 1 Deliverable:** Working CLI that slices OpenAPI specs, connects to `.cursor/mcp.json`, runs against the local FastAPI sandbox using Cursor's free/`auto` model, and captures token telemetry.

### Week 2: Batch MCP Server, Test Generation & Execution Engine

- **Phase 2A — AI Test Case Generator:** Implement `test_generator.py` with concise prompt templates, Pydantic validation, bounded JSON retry loops, and scenario deduplication.
- **Phase 2B — Deterministic Execution Engine:** Build `request_executor.py` (`HTTPX`) and `response_validator.py` (`jsonschema`) with `seed_data.yaml` support for stateful routes.
- **Phase 2C — Batch MCP Server:** Implement `src/mcp/server.py` over `stdio` exposing `get_endpoint_spec`, `list_endpoints`, `execute_test_batch`, `read_seed_data`, and `save_execution_report`.

**Week 2 Deliverable:** End-to-end agent loop generating tests, executing them in a single batch MCP call, and validating responses deterministically.

### Week 3: Budget-Aware Model Router, AI Failure Triage & Guardrails

- **Phase 3A — Failure-Only AI Triage:** Implement `failure_analyzer.py` so only failed `ExecutionResult` items are sent to Cursor CLI for structured root-cause categorization and fix suggestions.
- **Phase 3B — Budget-Aware Model Router & Token Telemetry:** Implement `model_router.py`, `token_tracker.py`, and `cost_calculator.py` supporting budget profiles (`free`, `balanced`, `performance`), `--model` / `--budget-usd` overrides, automatic free-tier fallback, spec-hash caching, and hybrid telemetry (`cursor_cli_json` + `tiktoken` fallback).
- **Phase 3C — Credential Redaction & Resilience:** Add log redaction filters for `Authorization` / `X-API-Key` headers, exponential backoff for Cursor CLI rate limits, and graceful handling of MCP/API timeouts.

**Week 3 Deliverable:** Cost-aware, budget-configurable, failure-triaging agent with hard budget safeguards and credential redaction.

### Week 4: CI/CD Reporting, Comprehensive Testing & Documentation

- **Phase 4A — CI-Ready Reporting:** Implement `json_reporter.py` and `junit_reporter.py` alongside `Rich` CLI summary tables.
- **Phase 4B — Automated Test Suite:** Write unit tests (spec slicing, Pydantic validation, model routing, cost math, redaction) and integration/E2E tests against the FastAPI sandbox.
- **Phase 4C — Documentation & Mentor Demo:** Write a comprehensive `README.md` with architecture diagrams, setup steps, CLI reference, budget profile configuration guide, and reproducible demo commands against `tests/sandbox_api/`.

**Week 4 Deliverable:** Production-grade, reusable CLI utility ready for mentor sign-off.

---

## 8. Budget-Aware Model Configuration & Cost Optimization

### Configurable Budget Profiles (`config/config.yaml`)

Users can switch models without modifying source code by changing `active_profile`, configuring stage overrides, or passing `--profile` / `--model` / `--budget-usd` at runtime:

```yaml
ai:
  runtime: "cursor_cli"
  active_profile: "free"              # free | balanced | performance
  auto_downgrade_to_free: true        # Fall back to 'free' profile if budget threshold is hit
  stage_overrides:
    test_generation: null             # Inherits active_profile when null
    failure_triage: null              # Optional override (e.g., "balanced" for deeper triage)

  profiles:
    free:
      model: "auto"                   # Cursor subscription included/free models
      input_cost_per_1k: 0.0
      output_cost_per_1k: 0.0
      max_tokens_per_run: 15000
      description: "Zero marginal cost using Cursor included/free models"

    balanced:
      model: "gpt-4o-mini"
      input_cost_per_1k: 0.00015
      output_cost_per_1k: 0.00060
      max_tokens_per_run: 25000
      description: "Low-cost fast tier for larger specs"

    performance:
      model: "claude-3-7-sonnet"
      input_cost_per_1k: 0.003
      output_cost_per_1k: 0.015
      max_tokens_per_run: 40000
      description: "High-reasoning tier when paid credits are budgeted"
```

### Architectural Token & Cost Discipline

| Strategy | Architectural Implementation |
|---|---|
| Deterministic spec compression | Resolve `$ref`s and strip prose in Python before calling Cursor CLI |
| Endpoint/tag slicing | Process one tag or endpoint group at a time to prevent context bloat |
| Batch MCP execution | Use `execute_test_batch` instead of per-test tool calls to avoid quadratic history growth |
| Deterministic assertions | Run status code and JSON schema checks in Python—zero LLM calls for passing tests |
| Failure-only triage | Send only failed request/response pairs to the AI Failure Analyzer |
| Budget-based model routing | Default to `free` (`auto`), allow per-stage model profiles, and auto-downgrade on budget caps |
| Hybrid telemetry tracking | Parse exact tokens from Cursor CLI JSON output, with local `tiktoken` fallback when omitted |
| Spec-hash caching | Skip regenerating tests if the sliced spec hash, prompt version, and model are unchanged |

### Example Execution Summary (`reports/RUN-001.json`)

```json
{
  "execution_id": "RUN-001",
  "target_environment": "local-sandbox",
  "spec_slice": "tag:orders",
  "summary": {
    "total_tests": 24,
    "passed": 20,
    "failed": 4,
    "skipped": 0,
    "duration_ms": 1420
  },
  "ai_telemetry": {
    "runtime": "cursor_cli",
    "profile_used": "free",
    "model_used": "auto",
    "telemetry_source": "local_tiktoken_estimate",
    "input_tokens": 4120,
    "output_tokens": 1680,
    "total_tokens": 5800,
    "budget_limit_tokens": 15000,
    "estimated_cost_usd": 0.0
  },
  "status": "COMPLETED_WITH_FAILURES"
}
```

---

## 9. Error Handling, Security, and Reliability

Every failure mode is explicitly caught, logged (with secrets redacted), categorized, and surfaced in both the CLI exit code and final report:

| Scenario | Expected Handling |
|---|---|
| Invalid or cyclic OpenAPI spec | Fail fast in `spec_parser.py` with line/path error before invoking Cursor CLI |
| Malformed AI JSON output | Catch Pydantic `ValidationError`, feed error back to Cursor CLI (max 2 retries), then fail cleanly |
| Cursor CLI auth or binary missing | Detect missing `agent` binary or unauthenticated session and prompt user to run `agent login` |
| Cursor rate limit / quota hit (`429`) | Bounded exponential backoff with jitter, or auto-fallback to `free` (`auto`) model if configured |
| Token or USD budget exceeded | Auto-downgrade to `free` profile if enabled, or halt AI calls cleanly and save partial results |
| MCP `stdio` server crash/timeout | Validate `.cursor/mcp.json`, catch subprocess/transport error, clean up process, report tool failure |
| Target API timeout / connection error | Record test as `FAILED` (`Environment/Timeout`), continue remaining batch tests |
| Target API `500` response | Capture redacted trace and route to AI Failure Analyzer |
| Sensitive credentials in logs/reports | Automatically mask `Authorization`, `Cookie`, `X-API-Key`, and token fields (`***REDACTED***`) |

---

## 10. CLI Commands and Expected Usage

```bash
# Display available commands and options
qe-agent --help

# Start the deterministic local sandbox API for testing/demos
qe-agent sandbox --port 8000

# Preview sliced OpenAPI endpoints and estimated prompt token footprint
qe-agent inspect-spec --spec tests/sandbox_api/openapi.yaml --tag users

# Generate Pydantic-validated test cases using the default free Cursor profile
qe-agent generate --spec tests/sandbox_api/openapi.yaml --tag users --out reports/tests.json

# Execute an existing test suite deterministically (zero AI tokens used)
qe-agent execute --tests reports/tests.json --base-url http://localhost:8000

# Run full agentic workflow using Cursor free/auto model (default)
qe-agent run   --spec tests/sandbox_api/openapi.yaml   --base-url http://localhost:8000   --tag users   --profile free   --max-tokens 15000   --format junit,json

# Run with a custom model or USD budget cap (auto-downgrades to free if cap is approached)
qe-agent run   --spec tests/sandbox_api/openapi.yaml   --base-url http://localhost:8000   --tag users   --profile balanced   --budget-usd 0.05

# Override model directly via CLI flag
qe-agent run   --spec tests/sandbox_api/openapi.yaml   --base-url http://localhost:8000   --tag users   --model gemini-2.5-flash

# Inspect token consumption, model profile, and cost breakdown for a previous run
qe-agent usage --run-id RUN-001
```

---

## 11. Testing Strategy

| Testing Area | Validation Scope |
|---|---|
| Unit tests | OpenAPI `$ref` resolution, prose stripping, Pydantic contract validation, model router, cost math, credential redaction |
| Sandbox integration tests | Running `execute_test_batch` against `tests/sandbox_api/` to verify detection of planted bugs |
| AI contract & retry tests | Simulating malformed JSON responses to verify bounded retry and fallback behavior |
| MCP `stdio` tests | Verifying `.cursor/mcp.json` registration, MCP server lifecycle, tool discovery, and clean teardown |
| Budget & model-routing tests | Verifying `--profile`, `--model`, `--budget-usd`, and automatic downgrade to `free` (`auto`) |
| CI/CD artifact tests | Validating generated `JUnit XML` against standard JUnit schemas |
| End-to-end workflow tests | Full `qe-agent run` execution from OpenAPI YAML to final JSON/JUnit report |

---

## 12. README and Documentation Requirements

The repository `README.md` will allow any engineer to install and run the tool within 10 minutes:

1. **Overview & Architecture:** Hybrid Python + Cursor CLI + MCP `stdio` diagram and design rationale.
2. **Prerequisites & Installation:** Python 3.11+, Cursor CLI installation (`agent login`), `pip install -e .`.
3. **Configuration & Budget Profiles Reference:** `config.yaml` options (`free`, `balanced`, `performance` profiles, stage overrides, per-token pricing, budget caps, auto-downgrade, redaction keys).
4. **Quickstart with Built-in Sandbox:** Step-by-step commands to launch `qe-agent sandbox` and run `qe-agent run --profile free`.
5. **CLI Command Reference:** Flags (`--profile`, `--model`, `--budget-usd`, `--max-tokens`), exit codes (`0` pass, `1` test failures, `2` config/budget/system error), and examples.
6. **CI/CD Integration Guide:** Sample GitHub Actions workflow consuming `junit.xml` output.
7. **Token Economics & Telemetry:** How budget-based model routing, hybrid telemetry (`cursor_cli_json` + `tiktoken`), spec slicing, and batch execution minimize cost.
8. **Troubleshooting & Limitations:** Common Cursor CLI auth issues, `.cursor/mcp.json` setup, rate limits, and stateful API caveats.

---

## 13. Definition of Done (DoD)

- [ ] Installable Python CLI (`qe-agent`) with `Typer` + `Rich` interface.
- [x] Deterministic OpenAPI/Swagger project & Pydantic contract foundation (`TestCase`, `ExecutionResult`, `FailureAnalysis`) — *Phase 1A*.
- [x] Built-in FastAPI deterministic sandbox (`tests/sandbox_api/`) with intentional bugs for reliable demos — *Phase 1B*.
- [x] Deterministic OpenAPI/Swagger parser with `$ref` resolution, prose stripping, and tag slicing — *Phase 1C*.
- [x] Headless Cursor CLI integration (`agent -p --output-format json --force`) with `.cursor/mcp.json` `stdio` registration — *Phase 2C*.
- [x] Budget-aware model router (`free` / `auto`, `balanced`, `performance`, `--model` override) with auto-downgrade guardrails — *Phase 3B*.
- [x] Credential Redaction & Resilience — redact `Authorization`/`X-API-Key` headers, exponential backoff for Cursor CLI rate limits, graceful timeout handling — *Phase 3C*.
- [x] MCP `stdio` server exposing `execute_test_batch` and spec/report tools with clean lifecycle teardown.
- [x] Deterministic HTTPX execution engine and JSON Schema validator with `seed_data` support — *Phase 2B*.
- [x] AI Test Case Generator with prompt templates, Pydantic validation, bounded retry, deduplication — *Phase 2A*.
- [x] Failure-only AI triage categorizing root causes and suggesting fixes — *Phase 3A*.
- [ ] Hybrid token telemetry (`cursor_cli_json` + `tiktoken` fallback), spec-hash caching
- [x] JSON and JUnit XML report generation verified against CI standards — *Phase 4A*.
- [x] Automated Test Suite — unit tests for spec parsing, contracts, cost math, redaction, model router, failure analyzer, Cursor client, reporters; integration tests against sandbox — *Phase 4B*.
- [x] Unit, integration, and E2E test suites passing via `pytest` (202 tests passing).
- [x] Complete `README.md` ready for team adoption and mentor evaluation.
