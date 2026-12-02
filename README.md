# QE Agent — AI-Powered API Testing Capstone Project 3

A deterministic test-case generation, execution, and failure-triage CLI for OpenAPI 3.x specifications. Built for the Generative AI & Prompt Engineering Capstone Project 3.

---

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Quick Start](#quick-start)
- [CLI Reference](#cli-reference)
- [Configuration Guide](#configuration-guide)
- [Demo Walkthrough](#demo-walkthrough)
- [Test Coverage](#test-coverage)
- [Budget & Credits](#budget--credits)
- [Project Structure](#project-structure)
- [Phases & Deliverables](#phases--deliverables)
- [R Systems Team Deliverables](#r-systems-team-deliverables)
- [License](#license)

---

## Overview

QE Agent is a CLI-based API testing framework that:

1. **Parses** OpenAPI 3.x / Swagger 2.0 specs (dereferences `$ref`, strips prose)
2. **Generates** Pydantic-validated test cases across 5 scenario categories (`positive`, `negative`, `boundary`, `auth`, `schema`)
3. **Executes** test cases against a target API via HTTPX with retries and timeouts
4. **Validates** responses against expected status codes and JSON schemas
5. **Triages** failures with AI-powered root-cause analysis (optional, consumes Cursor credits)
6. **Reports** results as JSON and JUnit XML for CI integration

**Zero AI credits consumed by default** — deterministic generation and execution run entirely offline. Cursor CLI invocation (`--ai` / `--triage`) is opt-in only.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         QE Agent CLI                            │
│  (Typer + Rich)                                                 │
├─────────────────────────────────────────────────────────────────┤
│  inspect-spec   generate   execute   run   triage   usage       │
└─────────────────────────────────────────────────────────────────┘
                              │
          ┌───────────────────┼───────────────────┐
          ▼                   ▼                   ▼
   ┌─────────────┐   ┌──────────────┐   ┌──────────────┐
   │ spec_parser │   │ test_generator│   │  request_executor│
   │  (Phase 1C) │   │  (Phase 2A)   │   │  (Phase 2B)    │
   └─────────────┘   └──────────────┘   └──────────────┘
                              │
          ┌───────────────────┼───────────────────┐
          ▼                   ▼                   ▼
   ┌─────────────┐   ┌──────────────┐   ┌──────────────┐
   │  response_  │   │   failure_   │   │   model_router │
   │   validator │   │   analyzer   │   │     (Phase 3B) │
   │  (Phase 2B) │   │   (Phase 3A) │   │                │
   └─────────────┘   └──────────────┘   └──────────────┘
                              │
          ┌───────────────────┼───────────────────┐
          ▼                   ▼                   ▼
   ┌─────────────┐   ┌──────────────┐   ┌──────────────┐
   │   mcp/      │   │   reporting/ │   │    utils/    │
   │  server.py  │   │ json_reporter│   │   redactor.py│
   │  (Phase 2C) │   │  (Phase 4A)  │   │  (Phase 3C)  │
   └─────────────┘   └──────────────┘   └──────────────┘
```

### Data Flow

```
OpenAPI Spec → spec_parser → Test Cases (TestCase Pydantic models)
                                           ↓
                                    request_executor → Sandbox API
                                           ↓
                                    ExecutionResult (Pydantic)
                                           ↓
                                    ResponseValidator → Pass/Fail
                                           ↓
                                    (optional) FailureAnalyzer → Root Cause
                                           ↓
                                    JSONReporter / JUnitReporter → Report
```

---

## Quick Start

### Prerequisites

- Python 3.11+
- `pip` or `poetry`
- A running FastAPI sandbox (see sandbox below)

### Installation

```bash
# Clone the repository
cd /Users/navneetchaudhary/Documents/AI-Course/Generative AI and Prompt Engineering For Absolute Beginners/Kilo_Space

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -e .

# Verify CLI
.venv/bin/python -m src.cli.main --help
```

### Start the Sandbox API

The sandbox runs locally on port 8123 and contains intentional defects for demonstration:

```bash
# Terminal 1: Start sandbox
.venv/bin/python -m src.cli.main sandbox --port 8123

# Verify it's running
curl http://localhost:8123/health
```

---

## CLI Reference

### `inspect-spec` — Inspect an OpenAPI spec

```bash
.venv/bin/python -m src.cli.main inspect-spec tests/sandbox_api/openapi.yaml
```

Options:
- `--tag`, `-t` — Filter endpoints by OpenAPI tag

### `sandbox` — Start the test sandbox

```bash
.venv/bin/python -m src.cli.main sandbox --port 8123
```

### `generate` — Generate test cases

**Deterministic (zero credits):**
```bash
.venv/bin/python -m src.cli.main generate tests/sandbox_api/openapi.yaml --tag users --out reports/test_gen.json
```

**AI-backed via Cursor CLI (consumes credits):**
```bash
.venv/bin/python -m src.cli.main generate tests/sandbox_api/openapi.yaml --tag users --ai --profile free --out reports/test_gen.json
```

Options:
- `--tag`, `-t` — Filter by OpenAPI tag
- `--out`, `-o` — Output JSON file path
- `--ai` — Use Cursor CLI for AI-backed generation (consumes tokens/credits)
- `--profile` — Model profile: `free` (default), `balanced`, `performance`
- `--categories` — Comma-separated scenario categories (`positive`, `negative`, `boundary`, `auth`, `schema`)
- `--max-tokens` — Max token budget (default: 15000)
- `--budget-usd` — Max USD budget cap

### `execute` — Execute test cases against sandbox

```bash
.venv/bin/python -m src.cli.main execute reports/test_gen.json --base-url http://localhost:8123
```

Options:
- `--base-url`, `-b` — Target API base URL (default: `http://localhost:8123`)
- `--seed-data`, `-s` — Path to seed_data.yaml for path params and auth tokens

### `run` — Full workflow (generate → execute → report)

```bash
# Deterministic (zero credits)
.venv/bin/python -m src.cli.main run tests/sandbox_api/openapi.yaml --tag users --base-url http://localhost:8123 --out reports/run.json

# With AI generation (consumes credits)
.venv/bin/python -m src.cli.main run tests/sandbox_api/openapi.yaml --tag users --base-url http://localhost:8123 --ai --profile free --out reports/run.json

# With budget caps
.venv/bin/python -m src.cli.main run tests/sandbox_api/openapi.yaml --tag users --base-url http://localhost:8123 --budget-usd 0.05 --max-tokens 5000

# With JUnit XML output for CI
.venv/bin/python -m src.cli.main run tests/sandbox_api/openapi.yaml --tag users --base-url http://localhost:8123 --format junit --out reports/run.json

# EventHub (live API) — full AI workflow; requires tests/eventhub/seed_data.yaml
.venv/bin/python -m src.cli.main run tests/eventhub/openapi.json \
  --tag Health \
  --base-url https://api.eventhub.rahulshettyacademy.com/api \
  --seed-data tests/eventhub/seed_data.yaml \
  --out reports/eventhub/eventhub_health_run.json \
  --tests-out reports/eventhub/eventhub_health_tests.json \
  --ai --triage --profile free --max-tokens 15000
```

Options:
- `--tag`, `-t` — Filter by OpenAPI tag
- `--out`, `-o` — Output JSON run report path
- `--tests-out` — Save generated test cases (default: `<report-stem>_tests.json`)
- `--seed-data`, `-s` — Path to `seed_data.yaml` (default: sandbox seed)
- `--categories` — Comma-separated categories (`positive`, `negative`, `boundary`, `auth`, `schema`)
- `--format`, `-f` — Report format: `json` (default), `junit`, or `both`
- `--max-tokens` — Max token budget (default: 15000)
- `--profile` — Model profile: `free` (default), `balanced`, `performance`
- `--budget-usd` — Max USD budget cap
- `--ai` — Use Cursor CLI for AI-backed **generation** (consumes credits)
- `--triage` — Run AI failure triage on **failed** results only (consumes credits)

### `triage` — AI failure analysis

```bash
.venv/bin/python -m src.cli.main triage reports/run_results.json --profile free
```

Options:
- `--profile` — Model profile: `free` (default), `balanced`, `performance`
- `--max-tokens` — Max token budget (default: 15000)
- `--budget-usd` — Max USD budget cap

### `usage` — Show token telemetry

```bash
.venv/bin/python -m src.cli.main usage
```

---

## Configuration Guide

### `config/config.yaml`

All AI-related configuration lives in `config/config.yaml`:

```yaml
ai:
  runtime: "cursor_cli"
  active_profile: "free"
  auto_downgrade_to_free: true
  stage_overrides:
    test_generation: null
    failure_triage: null

  profiles:
    free:
      model: "auto"
      input_cost_per_1k: 0.0
      output_cost_per_1k: 0.0
      max_tokens_per_run: 15000
      description: "Zero marginal cost using Cursor included/free models"

    balanced:
      model: "gpt-5.3-codex-low"
      input_cost_per_1k: 0.00015
      output_cost_per_1k: 0.00060
      max_tokens_per_run: 25000
      description: "Low-cost fast tier for larger specs"

    performance:
      model: "claude-opus-5-think"
      input_cost_per_1k: 0.003
      output_cost_per_1k: 0.015
      max_tokens_per_run: 40000
      description: "High-reasoning tier when paid credits are budgeted"

  categories:
    - positive
    - negative
    - boundary
    - auth
    - schema

  max_retries: 2

cli:
  default_base_url: "http://localhost:8123"
  default_profile: "free"
  default_max_tokens: 15000
```

### Profile Selection

| Profile | Model | Cost per 1K tokens | Use Case |
|---------|-------|-------------------|----------|
| `free` | `auto` (Cursor included) | $0.000 | Daily development, testing |
| `balanced` | `gpt-5.3-codex-low` | ~$0.00075 | Larger specs, faster generation |
| `performance` | `claude-opus-5-think` | ~$0.018 | Complex reasoning, failure triage |

### Budget Guardrails

- **`--max-tokens`** — Hard token cap per run
- **`--budget-usd`** — Hard USD budget cap per run
- **Auto-downgrade** — When 80% of a cap is reached, automatically switches to `free` profile
- **Only `generate --ai` and `triage` consume credits** — deterministic execution is always free

---

## Demo Walkthrough

### Prerequisites

1. Sandbox running on port 8123:
   ```bash
   .venv/bin/python -m src.cli.main sandbox --port 8123
   ```

2. Cursor CLI authenticated (for AI features):
   ```bash
   agent login
   ```

### End-to-End Demo

#### Step 1: Inspect the spec

```bash
.venv/bin/python -m src.cli.main inspect-spec tests/sandbox_api/openapi.yaml --tag users
```

#### Step 2: Generate test cases (deterministic, zero credits)

```bash
.venv/bin/python -m src.cli.main generate tests/sandbox_api/openapi.yaml --tag users --out reports/test_gen.json
```

#### Step 3: Execute against sandbox

```bash
.venv/bin/python -m src.cli.main execute reports/test_gen.json --base-url http://localhost:8123 --seed-data tests/sandbox_api/seed_data.yaml --out reports/execution_results.json
```

#### Step 4: Full workflow with AI triage

```bash
.venv/bin/python -m src.cli.main run tests/sandbox_api/openapi.yaml --tag users --base-url http://localhost:8123 --triage --profile free --out reports/run_results.json
```

#### Step 5: Generate CI-ready JUnit report

```bash
.venv/bin/python -m src.cli.main run tests/sandbox_api/openapi.yaml --tag users --base-url http://localhost:8123 --format junit --out reports/run.json
```

#### Step 6: Triage failures with AI (consumes credits)

```bash
.venv/bin/python -m src.cli.main triage reports/run_results.json --profile free
```

---

## Test Coverage

| Test File | Tests | Coverage |
|---|---|---|
| `test_token_counter.py` | 19 | Token counting |
| `test_test_generator.py` | 11 | Test case generation |
| `test_request_executor.py` | 12 | HTTP execution |
| `test_response_validator.py` | 11 | Response validation |
| `test_cursor_client.py` | 14 | Cursor CLI wrapper |
| `test_failure_analyzer.py` | 9 | Failure triage |
| `test_cost_calculator.py` | 11 | Cost calculation |
| `test_token_tracker.py` | 12 | Token tracking/budget |
| `test_model_router.py` | 11 | Model routing |
| `test_cursor_client_retry.py` | 9 | Cursor CLI retry logic |
| `test_redactor.py` | 9 | Credential redaction |
| `test_json_reporter.py` | 5 | JSON report generation |
| `test_junit_reporter.py` | 7 | JUnit XML generation |
| `test_spec_parser.py` | 24 | OpenAPI spec parsing |
| `test_contracts.py` | 13 | Pydantic data contracts |
| `test_week1_deliverable.py` | 18 | Integration/E2E against sandbox |
| **Total** | **165** | **~100% coverage of core modules** |

Run the full suite:

```bash
.venv/bin/pytest tests/
```

---

## Budget & Credits

### Cursor CLI Token Usage

| Action | Consumes Credits? | Default Profile | Est. Cost |
|--------|------------------|-----------------|-----------|
| `generate` (no `--ai`) | ❌ No | N/A | $0.00 |
| `generate --ai` | ✅ Yes | `free` ($0) | $0.00 |
| `generate --ai --profile balanced` | ✅ Yes | `balanced` | ~$0.001–$0.003 per run |
| `execute` | ❌ No | N/A | $0.00 |
| `run` (no `--ai`/`--triage`) | ❌ No | N/A | $0.00 |
| `run --triage` | ✅ Yes | `free` ($0) | $0.00 |
| `triage` | ✅ Yes | `free` ($0) | $0.00 |

### Budget Guardrails

By default the CLI uses **strict** enforcement (`strict_budget_enforcement: true` in `config/config.yaml`):

- `--max-tokens` — Blocks Cursor calls when **cumulative + estimated prompt + output reserve** would exceed the cap (default: 15000)
- `--budget-usd` — Blocks when projected USD cost would exceed the cap
- Pre-flight check runs **immediately before each** `agent -p` call (generation and triage, including retries)
- Post-call totals use Cursor `usage` when present, otherwise **tiktoken** on prompt + response
- `--allow-downgrade` — Soft mode: legacy auto-downgrade near caps (may still invoke AI on `free`); not strict blocking

**Important:** Cursor bills its own dashboard. This tool enforces **local** caps so runs stop before blowing past your limits; dashboard remains the billing source of truth.

---

## Project Structure

```
Kilo_Space/
├── pyproject.toml              # Project config + dependencies
├── .cursor/mcp.json            # MCP server registration for Cursor
├── WORK_LOG.md                 # Phase-by-phase work log
├── .venv/                      # Virtual environment
├── config/
│   ├── config.yaml                    # Budget profiles, stage overrides, categories
│   └── prompt_templates/
│       ├── test_generation.txt        # Versioned system prompt (v1)
│       └── failure_analysis.txt       # Versioned system prompt (v1)
├── reports/                    # Generated JSON/JUnit reports
│   ├── RUN-*.json
│   └── test_gen.json
├── src/
│   ├── __init__.py
│   ├── cli/
│   │   ├── __init__.py
│   │   └── main.py             # Typer CLI (7 commands)
│   ├── models/
│   │   ├── __init__.py
│   │   └── contracts.py        # TestCase, ExecutionResult, FailureAnalysis
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── cursor_client.py   # Cursor CLI wrapper: agent -p invocation, telemetry
│   │   └── model_router.py    # ModelRouter: budget-aware model selection per stage
│   ├── analyzer/
│   │   ├── __init__.py
│   │   └── failure_analyzer.py  # FailureAnalyzer: triage failed results
│   ├── api/
│   │   ├── __init__.py
│   │   ├── spec_parser.py      # OpenAPI load, $ref resolve, strip, slice
│   │   ├── request_executor.py # HTTPX execution with auth, retries, timeouts
│   │   └── response_validator.py # Status + JSON Schema validation via jsonschema
│   ├── generator/
│   │   ├── __init__.py
│   │   └── test_generator.py   # TestCaseGenerator: 5 categories, dedup, telemetry
│   ├── tracking/
│   │   ├── __init__.py
│   │   ├── cost_calculator.py   # CostCalculator: per-1K token rate cost computation
│   │   ├── token_counter.py    # tiktoken-based token counting
│   │   └── token_tracker.py    # TokenTracker: budget caps + auto-downgrade
│   ├── utils/
│   │   ├── __init__.py
│   │   └── redactor.py         # Credential redaction for headers, dicts, lists, text
│   ├── reporter/
│   │   ├── __init__.py
│   │   ├── json_reporter.py    # JSONReporter: JSON report output
│   │   └── junit_reporter.py   # JUnitReporter: JUnit XML report output
│   └── mcp/
│       ├── __init__.py
│       └── server.py           # MCP stdio server (5 tools)
├── tests/
│   ├── __init__.py
│   ├── unit/
│   │   ├── __init__.py
│   │   ├── test_token_counter.py    # 19 unit tests
│   │   ├── test_test_generator.py   # 11 unit tests
│   │   ├── test_request_executor.py # 12 unit tests
│   │   ├── test_response_validator.py # 11 unit tests
│   │   ├── test_cursor_client.py    # 14 unit tests (mocked)
│   │   ├── test_failure_analyzer.py # 9 unit tests (mocked)
│   │   ├── test_cost_calculator.py   # 11 unit tests (zero tokens)
│   │   ├── test_token_tracker.py     # 12 unit tests (zero tokens)
│   │   ├── test_model_router.py      # 11 unit tests (zero tokens)
│   │   ├── test_json_reporter.py     # 5 unit tests (zero tokens)
│   │   ├── test_junit_reporter.py    # 7 unit tests (zero tokens)
│   │   ├── test_redactor.py          # 9 unit tests (zero tokens)
│   │   └── test_cursor_client_retry.py # 9 unit tests (zero tokens)
│   ├── integration/
│   │   ├── __init__.py
│   │   └── test_week1_deliverable.py  # 18 integration tests
│   ├── fixtures/               # (empty)
│   └── sandbox_api/
│       ├── __init__.py
│       ├── app.py              # FastAPI sandbox with intentional bugs
│       ├── openapi.yaml        # OpenAPI 3.0.3 spec
│       └── seed_data.yaml      # Pre-seeded IDs/tokens for stateful endpoints
└── reports/                    # Generated JSON/JUnit reports
```

---

## Phases & Deliverables

| Phase | Item | Status | Description |
|-------|------|--------|-------------|
| 1A | Project & Contract Foundation | ✅ Complete | Pydantic data contracts (`TestCase`, `ExecutionResult`, `FailureAnalysis`) |
| 1B | Deterministic Sandbox API | ✅ Complete | FastAPI sandbox with intentional bugs |
| 1C | OpenAPI Pre-Processor | ✅ Complete | Spec loading, `$ref` resolution, prose stripping, tag slicing |
| 2A | AI Test Case Generator | ✅ Complete | 5 scenario categories, Pydantic validation, dedup |
| 2B | Deterministic Execution Engine | ✅ Complete | HTTPX execution, JSON Schema validation, seed data |
| 2C | Live Cursor CLI Integration | ✅ Complete | `agent -p` invocation, `.cursor/mcp.json` registration |
| 3A | AI Failure Analyzer | ✅ Complete | Failure categorization, bounded retry, deterministic fallback |
| 3B | Budget-Aware Model Router | ✅ Complete | Cost calculation, token tracking, auto-downgrade |
| 3C | Credential Redaction & Resilience | ✅ Complete | Secret header redaction, exponential backoff retry |
| 4A | CI Reporting | ✅ Complete | JSON + JUnit XML report generation |
| 4B | Automated Test Suite | ✅ Complete | 202 unit + integration tests |
| 4C | Documentation & README | ✅ Complete | This file |

---

## R Systems Team Deliverables

| Requirement | Location |
|-------------|----------|
| Working AI agent + sandbox | CLI `sandbox` + `run`; MCP in `.cursor/mcp.json`; `tests/sandbox_api/` |
| Architecture & design decisions | [Documentation/ARCHITECTURE_AND_ADR.md](Documentation/ARCHITECTURE_AND_ADR.md) |
| Setup instructions | [Documentation/SETUP.md](Documentation/SETUP.md) (this README for CLI detail) |
| Agent evaluation report | [Documentation/AGENT_EVALUATION_REPORT.md](Documentation/AGENT_EVALUATION_REPORT.md) |
| Demo Day script & lessons | [Documentation/DEMO_DAY.md](Documentation/DEMO_DAY.md) |

---

## License

MIT License — see LICENSE file for details.

---

## Support

For questions or issues, refer to:
- `WORK_LOG.md` — Phase-by-phase development log
- `Documentation/SETUP.md` — Environment and first run
- `Documentation/CLI_COMMAND_GUIDE.md` — Command examples
- `Documentation/Test_Plan/Capstone_Project_3_AI_Powered_API_Testing_Plan_v3.md` — Full test plan
