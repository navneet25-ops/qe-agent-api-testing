# QE Agent — CLI Command Guide

How to run **generator**, **validator** (execute + schema checks), and **bug analyzer** (failure triage) as a **combo** or **one step at a time**.

**Project root:**

```bash
cd "/Users/navneetchaudhary/Documents/AI-Course/Generative AI and Prompt Engineering For Absolute Beginners/Kilo_Space"
source .venv/bin/activate
```

After `pip install -e .`, you can use either:

- `python -m src.cli.main <command> …`
- `qe-agent <command> …`

There is **no separate `validate` command**. Validation is built into **`execute`** and **`run`** via `ResponseValidator` (status codes + JSON Schema).

---

## Prerequisites

### Terminal 1 — sandbox API

```bash
python -m src.cli.main sandbox --port 8123
```

Verify:

```bash
curl http://localhost:8123/health
```

### Terminal 2 — QE Agent commands

Use the examples below from the project root with the venv active.

---

## Combo — generator + validator + bug analyzer

### One command (recommended)

**Deterministic generation (zero AI credits for generation)**

```bash
python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --triage \
  --profile free \
  --out reports/run_combo.json
```

**AI generation + AI triage (consumes Cursor credits)**

```bash
python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --ai \
  --triage \
  --profile free \
  --max-tokens 15000 \
  --out reports/run_combo_ai.json
```

**With budget caps**

```bash
python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --triage \
  --budget-usd 0.05 \
  --max-tokens 5000 \
  --out reports/run_combo.json
```

**Outputs**

- `--out` → JSON report with execution `results`, summary, and metrics.
- With `--triage`, triage fields are merged into that report; failures are analyzed with `FailureAnalyzer` (AI when Cursor CLI is available).

**JUnit for CI (combo without changing triage behavior)**

```bash
python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --triage \
  --format both \
  --out reports/run_combo.json
```

---

### Three commands (staged combo)

Use this when you want to **show each stage separately** in a demo.

| Step | Role | What runs |
|------|------|-----------|
| 1 | **Generator** | `TestCaseGenerator` → `test_cases` JSON |
| 2 | **Validator** | `RequestExecutor` + `ResponseValidator` |
| 3 | **Bug analyzer** | `FailureAnalyzer` on failed `results` |

**Step 1 — generate only**

```bash
python -m src.cli.main generate tests/sandbox_api/openapi.yaml \
  --tag users \
  -o reports/test_gen.json
```

**Step 2 — execute + validate**

```bash
python -m src.cli.main execute reports/test_gen.json \
  --base-url http://localhost:8123 \
  --seed-data tests/sandbox_api/seed_data.yaml
```

> **Note:** `execute` prints results to the terminal only (no `--out` flag). For a file that `triage` can read, use **step 2 alternative** below.

**Step 2 alternative — gen + validate + saved report (no triage yet)**

```bash
python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --out reports/run_for_triage.json
```

**Step 3 — bug analyzer only**

```bash
python -m src.cli.main triage reports/run_for_triage.json --profile free
```

Also writes `reports/run_for_triage.triage.json` next to the input file.

**Staged with AI only where needed**

```bash
python -m src.cli.main generate tests/sandbox_api/openapi.yaml \
  --tag users \
  --ai \
  --profile free \
  -o reports/test_gen_ai.json

python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --out reports/run_for_triage.json

python -m src.cli.main triage reports/run_for_triage.json --profile free
```

---

## Single — generator only

**Deterministic (default, zero credits)**

```bash
python -m src.cli.main generate tests/sandbox_api/openapi.yaml \
  --tag users \
  -o reports/test_gen.json
```

**AI-backed**

```bash
python -m src.cli.main generate tests/sandbox_api/openapi.yaml \
  --tag users \
  --ai \
  --profile free \
  -o reports/test_gen.json
```

**Useful options**

- `--categories positive,negative,boundary,auth,schema`
- `--max-tokens 15000`
- `--budget-usd 0.05`

---

## Single — validator only (execute + validate)

Requires a JSON file from `generate` (top-level `test_cases` array).

```bash
python -m src.cli.main execute reports/test_gen.json \
  --base-url http://localhost:8123 \
  --seed-data tests/sandbox_api/seed_data.yaml
```

Output: Rich table + summary in the terminal (deterministic; zero AI credits).

---

## Single — bug analyzer only (triage)

Requires a JSON file with a top-level **`results`** array (e.g. from `run --out`).

```bash
python -m src.cli.main triage reports/run_for_triage.json \
  --profile free \
  --max-tokens 15000
```

**Options:** `--budget-usd`, `--profile` (`free` | `balanced` | `performance`).

Only **FAILED** results are sent for AI triage when Cursor CLI is used (token-efficient).

---

## Helper commands

| Purpose | Command |
|---------|---------|
| Inspect spec | `python -m src.cli.main inspect-spec tests/sandbox_api/openapi.yaml --tag users` |
| Token telemetry (last CLI session) | `python -m src.cli.main usage` |
| Token telemetry for a run id | `python -m src.cli.main usage RUN-xxxxxxxx` |

---

## Quick reference

| Goal | Command |
|------|---------|
| **All three in one shot** | `run … --triage --out reports/run.json` |
| **All three, split** | `run … -o reports/run.json` then `triage reports/run.json` |
| **Generate only** | `generate … -o reports/test_gen.json` |
| **Validate only** | `execute reports/test_gen.json …` |
| **Analyze bugs only** | `triage reports/<run>.json` |

---

## Credit / token notes

| Command | Default credits |
|---------|-----------------|
| `generate` (no `--ai`) | **Zero** — deterministic |
| `generate --ai` | Cursor CLI — consumes subscription/credits |
| `execute` | **Zero** |
| `run` (no `--ai`, no `--triage`) | **Zero** |
| `run --triage` or `triage` | Cursor CLI on failures (fallback if CLI unavailable) |

**Strict budgets (default):** `--max-tokens` and `--budget-usd` block each `agent -p` call when projected usage would exceed the cap. Use `--allow-downgrade` only for soft profile switching (not strict).

See also: [README.md](../README.md) (Budget & Credits), [config/config.yaml](../config/config.yaml).

---

## Related documentation

- [README.md](../README.md) — installation, architecture, full CLI reference
- [Capstone_Project_3_AI_Powered_API_Testing_Plan_v3.md](Test_Plan/Capstone_Project_3_AI_Powered_API_Testing_Plan_v3.md) — project scope and phases
- [SETUP.md](SETUP.md) — setup and EventHub notes