# EventHub integration (optional live target)

OpenAPI for Rahul Shetty EventHub is vendored as `openapi.json` (exported from Swagger UI init JS).

## Setup

1. Register a throwaway user on `https://api.eventhub.rahulshettyacademy.com/api/auth/register`.
2. Copy `seed_data.example.yaml` → `seed_data.yaml` and paste the JWT as `Bearer ...`.
3. Optionally `POST /events` with a **future** `eventDate` and set `events.id`.

## Run

```bash
python -m src.cli.main run tests/eventhub/openapi.json \
  --tag Health \
  --base-url https://api.eventhub.rahulshettyacademy.com/api \
  --seed-data tests/eventhub/seed_data.yaml \
  --out reports/eventhub/eventhub_health_run.json \
  --tests-out reports/eventhub/eventhub_health_tests.json
```

Full Cursor workflow: add `--ai --triage --profile free --max-tokens 15000` (requires `agent login`).