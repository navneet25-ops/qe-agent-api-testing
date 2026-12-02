# QE Agent — Evaluation Report

**Purpose:** Mentor / R Systems QE deliverable — approach, accuracy, limitations, cost per run.  
**Evidence runs:** `reports/eventhub/` (2026-12-02), sandbox integration suite `tests/integration/`.  
**Last updated:** 2026-12-02

---

## 1. Evaluation approach

### 1.1 What we measure

| Dimension | Method |
|-----------|--------|
| **Functional correctness** | 165+ unit tests; 18 integration tests against local sandbox |
| **OpenAPI fidelity** | Generated cases reference paths/methods from sliced spec |
| **Execution fidelity** | HTTP status match + optional JSON Schema validation |
| **AI usefulness** | Compare deterministic vs `--ai` generation; triage on known failures |
| **Cost** | `router_summary` / generation tracker in run JSON; profile `free` |

### 1.2 Targets used

| Target | Role |
|--------|------|
| `tests/sandbox_api/` | Ground truth for **planted defects** (reproducible failures) |
| EventHub `Health` tag | Live API — validates external base URL, seed auth, AI-generated happy paths |

---

## 2. Approach summary

1. **Pre-process** OpenAPI (internal `$ref`, tag slice).  
2. **Generate** cases: deterministic (5 categories) or **`--ai`** (Cursor).  
3. **Execute** via HTTPX (no LLM).  
4. **Validate** expected status and schema.  
5. **Triage** (optional): send **only FAILED** results to Cursor.  
6. **Report** JSON (+ optional JUnit); tests artifact for re-execution.

Design intent: **same pipeline** for CI and demo; AI improves steps 2 and 5 only.

---

## 3. Accuracy observations

### 3.1 Local sandbox (integration)

| Planted defect | Expected detection signal |
|----------------|---------------------------|
| `GET /users/9999999` → 500 | Status mismatch / server error category |
| `GET /admin/secrets` without auth | 200 with secret body (auth category) |
| `GET /orders/101` extra field | Schema validation failure possible |
| `POST /users` huge name → 500 | 500 vs expected 4xx |

**Result:** Integration suite (`test_week1_deliverable.py`) exercises executor + validator against sandbox — used as regression gate.

### 3.2 EventHub Health — deterministic `run`

**Artifact:** `reports/eventhub/eventhub_health_run_with_failure.json`  

| Metric | Value |
|--------|-------|
| Tests | 5 |
| Passed | 2 |
| Failed | 3 |
| `generation_ai` | false |

**Interpretation:** Default generator assumes auth/negative/boundary scenarios that return 4xx/401; public `/health` always returns **200**. Failures reflect **test oracle mismatch**, not EventHub outage. Suitable for **triage demos**.

### 3.3 EventHub Health — AI `run` (`--ai`)

**Artifact:** `reports/eventhub/eventhub_health_run.json` (RUN-be04ac07)  

| Metric | Value |
|--------|-------|
| Tests | 5 |
| Passed | 5 |
| Failed | 0 |
| `generation_ai_used` | true |

**Interpretation:** AI generation produced realistic health checks (status 200, schema aligned with `status` / `timestamp` / `dbStatus`). Improves **signal** on public endpoints vs pure rule templates.

### 3.4 Triage

| Scenario | Cursor called? | Evidence |
|----------|----------------|----------|
| 0 failures + `--triage` | **No** | Empty `triage_results`; `AI Used: false` |
| 3 failures (deterministic health) | **Yes** if `agent login` | Prior manual `triage` run produced categories (or heuristic fallback if CLI unavailable) |

**Accuracy of triage:** High for **status/schema mismatch** and **5xx**; medium when failure is “wrong expected status for public route” (model may blame spec vs API).

---

## 4. Limitations

1. **Deterministic payloads** — `test_value` defaults fail strict APIs (EventHub Events/Bookings).  
2. **Path params** — Requires flat keys in `seed_data.yaml` (`id`, not only nested `events.id` after flatten — nested groups are flattened but names must match `{id}`).  
3. **No remote spec URL** — Must vend OpenAPI locally.  
4. **Triage scope** — Passing tests never analyzed; all-green AI runs consume generate tokens only.  
5. **Cursor dependency** — `AI Used: false` when CLI not logged in; silent fallback to rules.  
6. **Category coupling** — `run` without `--categories` always generates five scenario types (noisy on simple GET health).  
7. **Single-threaded execution** — No parallel batch in CLI (MCP batch exists for tooling).

---

## 5. Cost per run

Profiles defined in `config/config.yaml`. **Observed runs (profile `free`):**

| Run ID / file | Flags | Generation tokens (tracker) | Triage tokens | USD (profile free) |
|---------------|-------|----------------------------|---------------|---------------------|
| RUN-be04ac07 / `eventhub_health_run.json` | `--ai`, `--triage`, max 10k | **3159** (2601 in + 558 out per router_summary in sidecar) | **0** (no failures) | **$0.00** |
| Deterministic health / `*_with_failure.json` | no `--ai` | 0 | Depends on `--triage` + fail count | **$0.00** on free |

**Typical ranges (estimates):**

| Mode | Cursor calls | Approx. tokens (Health slice) |
|------|--------------|-------------------------------|
| Offline `run` | 0 | 0 |
| `run --ai` only | 1× generate | 2k–4k (spec size dependent) |
| `run --triage` (3 failures) | 1× triage | +1k–3k (failure payload size) |
| `run --ai --triage` all pass | 1× generate | ~3k (triage skipped) |

Paid profiles (`balanced`, `performance`) use rates in `config.yaml`; `CostCalculator` accumulates USD for dashboards.

**Guardrails:** `--max-tokens` and `--budget-usd` block calls before `agent -p` when strict enforcement is on.

---

## 6. Recommendations for production use

1. Use **`--categories positive,schema`** for smoke endpoints.  
2. Keep **sandbox** in CI; use **EventHub** as optional scheduled job with rotated credentials.  
3. Treat **`generation_ai_used` / `triage_ai_used`** in JSON as audit fields.  
4. Add seed templates per environment; never commit JWT (`tests/eventhub/seed_data.yaml` gitignored).

---

## 7. Conclusion

QE Agent meets capstone goals: **working CLI + sandbox + optional Cursor** with measurable cost, documented fallbacks, and reproducible artifacts. **AI generation** improved pass rate on EventHub Health from 40% to 100% in recorded runs; **triage** is intentionally inactive when no failures occur, saving tokens.

For mentor review, pair this report with:

- `Documentation/DEMO_DAY.md` (live script)  
- `Documentation/ARCHITECTURE_AND_ADR.md` (design)  
- Sample artifacts under `reports/eventhub/`  