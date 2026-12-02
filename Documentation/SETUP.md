# Setup — Evaluators & New Team Members

Time to first successful run: **~10 minutes**.

---

## 1. Requirements

| Requirement | Version |
|-------------|---------|
| Python | 3.11+ |
| pip | current |
| Cursor CLI (optional, for `--ai` / `--triage`) | `agent` on PATH |

---

## 2. Install

```bash
cd Kilo_Space
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
python -m src.cli.main --help
```

---

## 3. Local sandbox (default target)

```bash
# Terminal A
python -m src.cli.main sandbox --port 8123
curl http://localhost:8123/health

# Terminal B
python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --seed-data tests/sandbox_api/seed_data.yaml \
  --out reports/sandbox_users_run.json
```

---

## 4. EventHub (optional)

1. Copy `tests/eventhub/seed_data.example.yaml` → `tests/eventhub/seed_data.yaml`  
2. Register/login at EventHub API; paste JWT.  
3. See `tests/eventhub/README.md`.

---

## 5. Cursor AI

```bash
agent login
```

Then:

```bash
python -m src.cli.main run tests/sandbox_api/openapi.yaml \
  --tag users \
  --base-url http://localhost:8123 \
  --ai --triage \
  --profile free \
  --out reports/ai_run.json
```

---

## 6. Run tests (regression)

```bash
pytest tests/ -q
```

---

## 7. Source repository

Initialize git in the project root (if not already):

```bash
git init
git add .
# Ensure tests/eventhub/seed_data.yaml is NOT staged (.gitignore)
git commit -m "QE Agent capstone deliverable"
git remote add origin <your-remote-url>
git push -u origin main
```

---

## 8. Documentation index

| Doc | Purpose |
|-----|---------|
| [README.md](../README.md) | Full CLI reference |
| [ARCHITECTURE_AND_ADR.md](./ARCHITECTURE_AND_ADR.md) | Design decisions |
| [AGENT_EVALUATION_REPORT.md](./AGENT_EVALUATION_REPORT.md) | Metrics & limits |
| [DEMO_DAY.md](./DEMO_DAY.md) | Presentation script |
| [CLI_COMMAND_GUIDE.md](./CLI_COMMAND_GUIDE.md) | Command cheat sheet |