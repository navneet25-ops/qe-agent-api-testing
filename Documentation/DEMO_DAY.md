# Demo Day — Live Script & Lessons Learned

**Duration:** 15–20 minutes  
**Prerequisites:** Python 3.11+, `.venv`, `pip install -e .`, `agent login` (for AI segments)

---

## 1. Narrative (30 seconds)

> QE Agent turns an OpenAPI spec into executed API tests with optional Cursor-powered **generation** and **failure triage**. A local **sandbox API** includes intentional bugs for reliable failure demos. We also validated against **EventHub** on the public internet.

---

## 2. Demo A — Sandbox defects (failures + triage) **recommended**

**Terminal 1 — start sandbox**

```bash
cd Kilo_Space
source .venv/bin/activate
python -m src.cli.main sandbox --port 8123
```

**Terminal 2 — run users tag (deterministic failures likely)**

```bash
python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --seed-data tests/sandbox_api/seed_data.yaml \
  --out reports/demo_sandbox_users.json \
  --tests-out reports/demo_sandbox_users_tests.json \
  --triage \
  --profile free \
  --max-tokens 15000
```

**Show:**

- Execution table with FAILED rows  
- `reports/demo_sandbox_users.triage.json` — hypotheses and fixes  
- Optional: `inspect-spec tests/sandbox_api/openapi.yaml --tag users`

**Talking point:** Execution is deterministic Python; only triage uses Cursor, and **only on failures**.

---

## 3. Demo B — EventHub Health with AI (green run)

```bash
python -m src.cli.main run tests/eventhub/openapi.json \
  --tag Health \
  --base-url https://api.eventhub.rahulshettyacademy.com/api \
  --seed-data tests/eventhub/seed_data.yaml \
  --out reports/eventhub/eventhub_health_run.json \
  --tests-out reports/eventhub/eventhub_health_tests.json \
  --ai \
  --triage \
  --profile free \
  --max-tokens 10000
```

**Show:**

- `Step 2: Generated … (AI-backed)` + generation token tracker  
- 5/5 PASSED  
- Empty triage table — explain **no Cursor call for triage** when all pass  
- Files: `eventhub_health_tests.json`, `eventhub_health_run.json`

---

## 4. Demo C — Contrast deterministic vs AI (optional 2 min)

```bash
# Offline — expect some failures on /health
python -m src.cli.main run tests/eventhub/openapi.json \
  --tag Health \
  --base-url https://api.eventhub.rahulshettyacademy.com/api \
  --out reports/eventhub/eventhub_health_run_with_failure.json \
  --tests-out reports/eventhub/eventhub_health_tests_with_failure.json
```

Compare pass counts with Demo B using `AGENT_EVALUATION_REPORT.md` table.

---

## 5. MCP angle (if judges use Cursor IDE)

- Open project in Cursor  
- `.cursor/mcp.json` registers **qe-agent** MCP  
- Tools: `list_endpoints`, `execute_test_batch`, `save_execution_report`, etc.  
- Same engine as CLI — “agent deployed in sandbox” includes IDE tooling

---

## 6. Lessons learned

1. **Reproducibility beats realism for teaching** — Sandbox defects make triage demos dependable; public APIs are better for “real wire” proof.  
2. **Separate AI stages** — Generate and triage are independent flags; costs scale with failures, not pass count.  
3. **Budget caps are product features** — `--max-tokens` prevented overrun anxiety in team demos (`free` profile ≈ $0).  
4. **OpenAPI on disk** — Export from Swagger UI once (`tests/eventhub/openapi.json`); URL alone was insufficient.  
5. **Seed data is part of the contract** — JWT and entity IDs must be documented (`seed_data.example.yaml`).  
6. **Fallback behavior** — When Cursor is offline, deterministic generate/triage still completes — important for CI and grading.  
7. **AI quality is endpoint-sensitive** — Health benefited from `--ai`; CRUD on EventHub still needs richer seeds and payloads.

---

## 7. Q&A cheat sheet

| Question | Answer |
|----------|--------|
| When is Cursor billed? | `generate --ai`, `run --ai`, `run --triage` / `triage` on failures |
| Is execution AI? | No — HTTPX only |
| Why empty triage? | All tests passed |
| Where are artifacts? | `reports/`; tests in `*_tests.json`; triage in `*.triage.json` |
| How do we limit cost? | `--max-tokens`, `--budget-usd`, profile `free` |

---

## 8. Deliverables map

| R Systems item | Document / artifact |
|----------------|---------------------|
| Working AI agent in sandbox | CLI + `sandbox` command + MCP |
| Architecture & ADRs | `Documentation/ARCHITECTURE_AND_ADR.md` |
| Repo + setup | `README.md`, `Documentation/SETUP.md` |
| Evaluation report | `Documentation/AGENT_EVALUATION_REPORT.md` |
| Demo + lessons | This file |