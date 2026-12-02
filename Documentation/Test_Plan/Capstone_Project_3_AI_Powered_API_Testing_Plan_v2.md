# Capstone Project 3: AI-Powered API Testing & Validation Assistant

## 1. Project Overview

**Project type:** Reusable AI-powered Quality Engineering utility  
**Interface:** Python CLI  
**AI integration:** Claude Code CLI (headless mode) / Claude  
**Tool integration:** Model Context Protocol (MCP over `stdio`)  
**Primary outputs:** Automated batch API test execution, validation reports (JSON, JUnit XML, rich CLI), AI-powered failure triage, and telemetry-verified token/cost summaries.

### Objective

Build a standalone, reusable AI-powered utility that helps QA and engineering teams validate APIs by analyzing OpenAPI/Swagger specifications, generating structured test scenarios, executing batch API requests deterministically, and intelligently triaging failures.

The utility acts as a cost-aware, contract-driven QA assistant rather than a brittle script. Given an OpenAPI/Swagger specification or endpoint filter, the utility will:

1. Deterministically parse, dereference (`$ref`), and slice the API specification per endpoint/tag in Python.
2. Identify positive, negative, boundary, authentication, and schema-validation test scenarios.
3. Generate contract-enforced test cases validated against strict Pydantic schemas.
4. Execute tests in batches via an MCP tool (`execute_test_batch`) to prevent quadratic token growth.
5. Validate actual status codes, headers, and response schemas deterministically in Python.
6. Pass *only* failed test payloads and context to Claude for root-cause analysis and triage.
7. Generate CI/CD-ready execution reports (JSON, JUnit XML, and rich terminal output).
8. Track verified input/output token consumption and enforce hard execution budgets.

---

## 2. Example Use Case

A QA engineer provides an OpenAPI/Swagger specification (YAML or JSON). The utility slices the spec by endpoint/tag and generates structured scenarios covering:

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
- Slice specifications by endpoint path or OpenAPI tag so Claude processes one resource group at a time.
- Extract HTTP methods, path/query/header parameters, request body schemas, authentication schemes, and expected response codes/schemas.

### 3.2 AI Test Case Generator

**Purpose:** Generate diverse, schema-compliant test scenarios using Claude.

- Generate positive, negative, boundary-value, missing-field, invalid-type, and auth/authz scenarios.
- Focus on stateless/idempotent operations by default, with optional `seed_data` / setup hooks from `config.yaml` to avoid false-positive `404` failures on stateful endpoints.
- Enforce a strict Pydantic `TestCase` contract for all generated outputs.
- Deduplicate identical test scenarios before execution.

### 3.3 MCP Tool Integration (Batch-Oriented `stdio` Server)

**Purpose:** Expose deterministic Python testing capabilities to Claude Code via Model Context Protocol over `stdio` (spawned and torn down cleanly per CLI run).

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
- Generate actionable root-cause hypotheses and step-by-step debugging recommendations using a strict Pydantic `FailureAnalysis` schema.

### 3.6 Context Engineering, Pydantic Contracts & Structured Output

**Purpose:** Guarantee type safety, reliability, and minimal prompt footprint across module boundaries.

- **Contract-First Data Models (`src/models/contracts.py`):**
  - `TestCase`: ID, endpoint, method, headers, query params, payload, expected status, expected schema, scenario category.
  - `ExecutionResult`: Test ID, pass/fail status, actual status code, latency (ms), schema errors, redacted request/response snapshot.
  - `FailureAnalysis`: Test ID, failure category, root-cause hypothesis, confidence level, recommended fix/repro step.
- Use concise, versioned system prompt templates (`config/prompt_templates/`).
- Validate all Claude responses through Pydantic with bounded auto-retry (max 2 retries with validation error feedback) on malformed JSON.

### 3.7 Token and Cost Tracker

**Purpose:** Enforce strict token budgets and provide accurate telemetry-backed cost reporting.

- Extract exact input/output token counts from Claude Code CLI's structured JSON telemetry (`claude -p --output-format json`).
- Calculate execution cost dynamically from configurable per-model token rates in `config.yaml`.
- Enforce pre-flight context size checks and hard per-run token budget caps (halting or prompting before exceeding thresholds).
- Cache/avoid duplicate LLM calls for unchanged endpoint specs.
- Report token metrics transparently (explicitly marking telemetry unavailable if stripped by a wrapper rather than fabricating estimates).

### 3.8 Execution Reporting & Deterministic Sandbox

**Purpose:** Deliver CI-ready artifacts and a reliable local target for validation and demos.

- **Reports:**
  - Machine-readable `JSON` report (full execution, triage, and token telemetry).
  - CI/CD-compatible `JUnit XML` report (integrates directly with GitHub Actions, GitLab CI, Jenkins).
  - Rich terminal summary table via `rich` CLI formatting.
  - *(Optional)* Lightweight Jinja2 HTML summary export.
- **Deterministic Sandbox API (`tests/sandbox_api/`):**
  - A self-contained FastAPI mock application featuring intentional, reproducible defects (e.g., unhandled `500` on boundary overflow, missing auth guard on a sensitive route, response schema mismatch) so end-to-end testing and mentor demonstrations never depend on flaky external public APIs.

---

## 4. Proposed System Architecture

The utility uses a hybrid control loop: Python owns specification slicing, deterministic HTTP execution, schema validation, and budget enforcement, while Claude Code CLI (invoked in headless JSON mode) acts as the reasoning agent communicating with Python tools over an MCP `stdio` server.

```text
QA Engineer / CI Pipeline
    |
    v
Python CLI Orchestrator (Typer + Rich)
(Spec Slicing, Budget Guardrails, Headless Claude Invocation, Reporting)
    |
    +---> Deterministic Spec Pre-Processor (OpenAPI $ref Resolution & Tag Slicing)
    |
    v
Claude Code CLI (`claude -p --output-format json`)
(Test Scenario Generation & Failure Triage Reasoning)
    |
    v  [MCP over stdio - per-run lifecycle]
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
Execution Artifacts (JSON Report, JUnit XML, Token & Cost Telemetry)
```

### Optimized Agent Workflow

1. User runs `qe-agent run --spec swagger.yaml --tag users`.
2. Python CLI parses the OpenAPI file, resolves `$ref` schemas, strips prose, and slices endpoints.
3. CLI checks pre-flight token estimates against the configured budget and spawns Claude Code CLI in headless mode with the `stdio` MCP server attached.
4. Agent fetches the sliced endpoint contract via `get_endpoint_spec` and generates a deduplicated list of Pydantic-validated `TestCase` objects.
5. Agent invokes `execute_test_batch` **once** per batch; Python executes all HTTP requests via `HTTPX` and validates status codes and response schemas deterministically.
6. `execute_test_batch` returns compact pass metrics alongside full request/response diagnostics **only for failed tests**.
7. Agent analyzes failed tests and emits structured `FailureAnalysis` objects.
8. CLI parses Claude's JSON telemetry for exact token usage, calculates cost, and writes JSON + JUnit XML reports.

---

## 5. Technology Stack

| Component | Recommended Technology |
|---|---|
| Programming language | Python 3.11+ |
| AI agent runtime | Claude Code CLI (`claude -p --output-format json`) |
| AI model | Configurable Claude model (via `config.yaml`) |
| Agent tool protocol | Model Context Protocol (MCP over `stdio`) |
| MCP implementation | Official Python MCP SDK (`mcp`) |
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
|-- config/
|   |-- config.yaml                  # Model pricing, token budgets, timeouts, sandbox URL
|   `-- prompt_templates/
|       |-- test_generation.txt
|       `-- failure_analysis.txt
|
|-- src/
|   |-- models/
|   |   `-- contracts.py             # Core Pydantic models: TestCase, ExecutionResult, FailureAnalysis
|   |
|   |-- cli/
|   |   `-- main.py                  # Typer CLI commands & Rich output formatting
|   |
|   |-- agent/
|   |   |-- claude_client.py         # Headless Claude Code CLI wrapper & JSON telemetry parser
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
|   |   |-- token_tracker.py         # Telemetry extraction & hard budget enforcement
|   |   `-- cost_calculator.py       # Configurable per-model token cost calculation
|   |
|   |-- reporting/
|   |   |-- json_reporter.py         # Full JSON execution & telemetry report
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

- **Phase 1A — Project & Contract Foundation:** Initialize Python 3.11+ project (`pyproject.toml`, `Typer`, `Rich`, `Pydantic`). Define `TestCase`, `ExecutionResult`, and `FailureAnalysis` in `src/models/contracts.py`.
- **Phase 1B — Deterministic Sandbox API:** Build the local FastAPI sandbox (`tests/sandbox_api/app.py`) with seeded endpoints and intentional bugs (e.g., `500` error on integer overflow, missing auth check on an admin route, schema drift).
- **Phase 1C — OpenAPI Pre-Processor & CLI Spike:** Build `spec_parser.py` (`$ref` resolution, prose stripping, tag slicing) and run a verification spike confirming `claude -p --output-format json` telemetry extraction and MCP `stdio` registration.

**Week 1 Deliverable:** Working CLI that slices OpenAPI specs, runs against the local FastAPI sandbox, and captures verified Claude CLI token telemetry.

### Week 2: Batch MCP Server, Test Generation & Execution Engine

- **Phase 2A — AI Test Case Generator:** Implement `test_generator.py` with concise prompt templates, Pydantic validation, bounded JSON retry loops, and scenario deduplication.
- **Phase 2B — Deterministic Execution Engine:** Build `request_executor.py` (`HTTPX`) and `response_validator.py` (`jsonschema`) with `seed_data.yaml` support for stateful routes.
- **Phase 2C — Batch MCP Server:** Implement `src/mcp/server.py` over `stdio` exposing `get_endpoint_spec`, `list_endpoints`, `execute_test_batch`, `read_seed_data`, and `save_execution_report`.

**Week 2 Deliverable:** End-to-end agent loop generating tests, executing them in a single batch MCP call, and validating responses deterministically.

### Week 3: AI Failure Triage, Context Engineering & Budget Guardrails

- **Phase 3A — Failure-Only AI Triage:** Implement `failure_analyzer.py` so only failed `ExecutionResult` items are sent to Claude for structured root-cause categorization and fix suggestions.
- **Phase 3B — Token Telemetry & Budget Enforcement:** Implement `token_tracker.py` and `cost_calculator.py` with pre-flight context size checks, response caching for unchanged specs, and hard token budget cutoffs.
- **Phase 3C — Credential Redaction & Resilience:** Add log redaction filters for `Authorization` / `X-API-Key` headers, exponential backoff for Claude rate limits, and graceful handling of MCP/API timeouts.

**Week 3 Deliverable:** Cost-aware, failure-triaging agent with hard budget safeguards and credential redaction.

### Week 4: CI/CD Reporting, Comprehensive Testing & Documentation

- **Phase 4A — CI-Ready Reporting:** Implement `json_reporter.py` and `junit_reporter.py` alongside `Rich` CLI summary tables.
- **Phase 4B — Automated Test Suite:** Write unit tests (spec slicing, Pydantic validation, cost calculation, redaction) and integration/E2E tests against the FastAPI sandbox.
- **Phase 4C — Documentation & Mentor Demo:** Write a comprehensive `README.md` with architecture diagrams, setup steps, CLI reference, and reproducible demo commands against `tests/sandbox_api/`.

**Week 4 Deliverable:** Production-grade, reusable CLI utility ready for mentor sign-off.

---

## 8. Token Management and Cost Optimization

Token discipline is enforced architecturally rather than left to prompt instructions alone:

| Strategy | Architectural Implementation |
|---|---|
| Deterministic spec compression | Resolve `$ref`s and strip prose in Python before calling Claude |
| Endpoint/tag slicing | Process one tag or endpoint group at a time to prevent context bloat |
| Batch MCP execution | Use `execute_test_batch` instead of per-test tool calls to avoid quadratic history growth |
| Deterministic assertions | Run status code and JSON schema checks in Python—zero LLM calls for passing tests |
| Failure-only triage | Send only failed request/response pairs to the AI Failure Analyzer |
| Telemetry-verified tracking | Parse exact token counts from `claude -p --output-format json` |
| Hard budget guardrails | Pre-flight token check + mid-run cutoff when `max_tokens_per_run` is reached |
| Spec-hash caching | Skip regenerating tests if the sliced spec hash and prompt version are unchanged |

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
    "model": "claude-sonnet-4-20250514",
    "telemetry_source": "claude_cli_json",
    "input_tokens": 4120,
    "output_tokens": 1680,
    "total_tokens": 5800,
    "budget_limit_tokens": 15000,
    "estimated_cost_usd": 0.0376
  },
  "status": "COMPLETED_WITH_FAILURES"
}
```

---

## 9. Error Handling, Security, and Reliability

Every failure mode is explicitly caught, logged (with secrets redacted), categorized, and surfaced in both the CLI exit code and final report:

| Scenario | Expected Handling |
|---|---|
| Invalid or cyclic OpenAPI spec | Fail fast in `spec_parser.py` with line/path error before invoking Claude |
| Malformed AI JSON output | Catch Pydantic `ValidationError`, feed error back to Claude (max 2 retries), then fail cleanly |
| Claude CLI auth or binary missing | Detect non-zero exit / missing `claude` binary and display setup instructions |
| Claude API rate limit (`429`) | Bounded exponential backoff with jitter; abort cleanly if max retries exceeded |
| Token budget exceeded | Halt further AI calls immediately, save partial execution results, exit with budget status |
| MCP `stdio` server crash/timeout | Catch subprocess/transport error, clean up child process, report tool failure |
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

# Generate Pydantic-validated test cases without executing them
qe-agent generate --spec tests/sandbox_api/openapi.yaml --tag users --out reports/tests.json

# Execute an existing test suite deterministically (zero AI tokens used)
qe-agent execute --tests reports/tests.json --base-url http://localhost:8000

# Run full agentic workflow (slice -> generate -> batch execute -> AI triage -> report)
qe-agent run \
  --spec tests/sandbox_api/openapi.yaml \
  --base-url http://localhost:8000 \
  --tag users \
  --max-tokens 15000 \
  --format junit,json

# Inspect token consumption and cost breakdown for a previous run
qe-agent usage --run-id RUN-001
```

---

## 11. Testing Strategy

| Testing Area | Validation Scope |
|---|---|
| Unit tests | OpenAPI `$ref` resolution, prose stripping, Pydantic contract validation, cost math, credential redaction |
| Sandbox integration tests | Running `execute_test_batch` against `tests/sandbox_api/` to verify detection of planted bugs |
| AI contract & retry tests | Simulating malformed JSON responses to verify bounded retry and fallback behavior |
| MCP `stdio` tests | Verifying MCP server lifecycle, tool discovery, argument validation, and clean teardown |
| Budget guardrail tests | Verifying execution halts cleanly when `max_tokens` threshold is crossed |
| CI/CD artifact tests | Validating generated `JUnit XML` against standard JUnit schemas |
| End-to-end workflow tests | Full `qe-agent run` execution from OpenAPI YAML to final JSON/JUnit report |

---

## 12. README and Documentation Requirements

The repository `README.md` will allow any engineer to install and run the tool within 10 minutes:

1. **Overview & Architecture:** Hybrid Python + Claude Code CLI + MCP `stdio` diagram and design rationale.
2. **Prerequisites & Installation:** Python 3.11+, Claude Code CLI installation/auth, `pip install -e .`.
3. **Configuration Reference:** `config.yaml` options (model selection, per-token pricing, budget caps, timeouts, redaction keys).
4. **Quickstart with Built-in Sandbox:** Step-by-step commands to launch `qe-agent sandbox` and run `qe-agent run`.
5. **CLI Command Reference:** Flags, exit codes (`0` pass, `1` test failures, `2` config/budget/system error), and examples.
6. **CI/CD Integration Guide:** Sample GitHub Actions workflow consuming `junit.xml` output.
7. **Token Economics & Telemetry:** How token budgets, spec slicing, and batch execution minimize cost.
8. **Troubleshooting & Limitations:** Common Claude CLI auth issues, rate limits, and stateful API caveats.

---

## 13. Definition of Done (DoD)

- [ ] Installable Python CLI (`qe-agent`) with `Typer` + `Rich` interface.
- [ ] Deterministic OpenAPI/Swagger parser with `$ref` resolution, prose stripping, and tag slicing.
- [ ] Core Pydantic contracts (`TestCase`, `ExecutionResult`, `FailureAnalysis`) enforced across all modules.
- [ ] Headless Claude Code CLI integration (`claude -p --output-format json`) with verified token telemetry parsing.
- [ ] MCP `stdio` server exposing `execute_test_batch` and spec/report tools with clean lifecycle teardown.
- [ ] Deterministic HTTPX execution engine and JSON Schema validator with `seed_data` support.
- [ ] Failure-only AI triage categorizing root causes and suggesting fixes.
- [ ] Hard token budget enforcement, spec-hash caching, and credential redaction in logs/reports.
- [ ] Built-in FastAPI deterministic sandbox (`tests/sandbox_api/`) with intentional bugs for reliable demos.
- [ ] JSON and JUnit XML report generation verified against CI standards.
- [ ] Unit, integration, and E2E test suites passing via `pytest`.
- [ ] Complete `README.md` ready for team adoption and mentor evaluation.
