# QE Agent — Architecture & Design Decisions

**Project:** Capstone Project 3 · AI-Powered API Testing  
**Audience:** R Systems Quality Engineering · Demo Day / mentor review  
**Last updated:** 2026-12-02

---

## 1. System context

QE Agent is a **hybrid** system: Python owns determinism (parse, execute, validate, report); **Cursor CLI** (`agent -p`) is an optional backend for **test generation** and **failure triage**. A **local FastAPI sandbox** provides reproducible defects; **EventHub** is an optional public integration target.

```mermaid
flowchart LR
  subgraph human
    Dev[Engineer / CI]
  end
  subgraph qe_agent [QE Agent - Python]
    CLI[Typer CLI]
    Parser[spec_parser]
    Gen[test_generator]
    Exec[request_executor]
    Val[response_validator]
    Rep[json / junit reporters]
    Budget[model_router + token_tracker]
  end
  subgraph ai [Optional Cursor]
    Agent[Cursor CLI agent -p]
  end
  subgraph targets [API targets]
    Sandbox[tests/sandbox_api FastAPI]
    EventHub[EventHub HTTPS API]
  end
  subgraph ide [Optional IDE]
    MCP[MCP stdio server]
  end
  Dev --> CLI
  CLI --> Parser --> Gen
  Gen -->|use_ai| Agent
  Gen --> Exec --> Val --> Rep
  Exec --> Sandbox
  Exec --> EventHub
  CLI -->|triage failures| Agent
  MCP --> Parser
  MCP --> Exec
  Budget --> Gen
  Budget --> CLI
```

---

## 2. Layered architecture

| Layer | Modules | Responsibility |
|-------|---------|----------------|
| **Interface** | `src/cli/main.py`, `src/mcp/server.py` | Commands, Rich UX, MCP tools for Cursor IDE |
| **Contracts** | `src/models/contracts.py` | `TestCase`, `ExecutionResult`, `FailureAnalysis` (Pydantic) |
| **Spec** | `src/api/spec_parser.py` | Load YAML/JSON OpenAPI, resolve `$ref`, slice by tag |
| **Generation** | `src/generator/test_generator.py` | 5 categories; deterministic or AI via Cursor |
| **Execution** | `src/api/request_executor.py`, `response_validator.py` | HTTPX, seed substitution, JSON Schema checks |
| **Analysis** | `src/analyzer/failure_analyzer.py` | Heuristic or AI triage on `FAILED` only |
| **Governance** | `src/agent/model_router.py`, `src/tracking/*` | Profiles, token/USD caps, pre-flight block |
| **Targets** | `tests/sandbox_api/`, `tests/eventhub/` | Local defects + live OpenAPI fixture |

---

## 3. Data flow (single `run`)

1. Load spec → optional `slice_by_tag`.
2. **Generate** test cases (deterministic rules or `--ai`).
3. Persist tests JSON (`--tests-out` or `<report-stem>_tests.json`).
4. **Execute** each case against `--base-url` with optional `--seed-data`.
5. Validate status + response schema → `PASSED` / `FAILED` / `ERRORED`.
6. Write run report (`--out`).
7. If `--triage` and there are failures → Cursor analyzes failures only; write `*.triage.json`.

Execution never calls the LLM; only generation and triage may.

---

## 4. Deployment model (“agent in the sandbox”)

| Surface | What “deployed” means | How to start |
|---------|----------------------|--------------|
| **Sandbox API** | In-process FastAPI with planted bugs | `python -m src.cli.main sandbox --port 8123` |
| **QE Agent CLI** | Installed editable package in `.venv` | `pip install -e .` |
| **MCP agent** | stdio server registered in `.cursor/mcp.json` | Open repo in Cursor; MCP loads `src.mcp.server` |
| **Cursor AI** | External CLI on engineer machine | `agent login` |

There is no cloud-hosted agent container in v1; “sandbox” = **local deterministic API + local agent process**, suitable for CI (JUnit) and mentor demos.

---

## 5. Architecture decision records (ADRs)

### ADR-001 — Deterministic path is default; AI is opt-in

**Status:** Accepted  

**Context:** Capstone requires reliable demos and CI without mandatory API spend.  

**Decision:** `generate` and `run` use rule-based generation unless `--ai`. `triage` runs only with `--triage` or `triage` command.  

**Consequences:** Predictable cost; mentors can grade offline runs. AI quality depends on Cursor availability.

---

### ADR-002 — Cursor CLI instead of in-process OpenAI SDK

**Status:** Accepted  

**Context:** Course standardizes on Cursor subscription and `agent -p` headless mode.  

**Decision:** `CursorClient` shells out to Cursor CLI; telemetry parsed from CLI JSON when present.  

**Consequences:** No API keys in repo; failures fall back to deterministic generate/triage.

---

### ADR-003 — Local FastAPI sandbox with intentional defects

**Status:** Accepted  

**Context:** Public APIs are flaky; triage demos need failures.  

**Decision:** `tests/sandbox_api/app.py` ships overflow 500, missing auth on `/admin/secrets`, schema drift on order 101.  

**Consequences:** Integration tests in `tests/integration/` assert bug detection; demos should include sandbox `users` tag.

---

### ADR-004 — OpenAPI spec must be on disk

**Status:** Accepted  

**Context:** `load_spec()` only reads local files (security, reproducibility).  

**Decision:** EventHub spec vendored under `tests/eventhub/openapi.json`.  

**Consequences:** Swagger URL alone is insufficient; export step documented in `tests/eventhub/README.md`.

---

### ADR-005 — Budget enforcement before each AI call

**Status:** Accepted  

**Context:** Prevent runaway token use during capstone demos.  

**Decision:** `ModelRouter.ensure_ai_call_allowed` + `--max-tokens` / `--budget-usd`; strict mode in `config/config.yaml`.  

**Consequences:** Runs abort when caps exceeded; `--profile free` reports ~$0 on included models.

---

### ADR-006 — Triage only failed tests

**Status:** Accepted  

**Context:** Token efficiency and signal quality.  

**Decision:** `FailureAnalyzer` filters `status == "FAILED"`; all-pass runs skip Cursor for triage.  

**Consequences:** Empty `.triage.json` on green runs is expected.

---

### ADR-007 — MCP for IDE integration (Phase 2C)

**Status:** Accepted  

**Context:** “Agent deployed” includes tool use inside Cursor.  

**Decision:** Five MCP tools: list/get spec, execute batch, read seed, save report.  

**Consequences:** Same core engine as CLI; not required for headless CI.

---

## 6. Non-goals (v1)

- No web UI or test management database  
- No automatic OpenAPI fetch from arbitrary URLs  
- No persistent multi-tenant auth store (seed YAML only)  
- No guaranteed parity between AI and deterministic test counts  

---

## 7. Related documents

- [README.md](../README.md) — setup and CLI reference  
- [SETUP.md](./SETUP.md) — evaluator quick start  
- [AGENT_EVALUATION_REPORT.md](./AGENT_EVALUATION_REPORT.md) — accuracy, cost, limits  
- [DEMO_DAY.md](./DEMO_DAY.md) — live script and lessons learned  