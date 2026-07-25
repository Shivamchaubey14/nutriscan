# NutriScan

**Point. Scan. Know.** — Scan your plate with your phone camera and get AI-generated food
identification, portion estimates, and calorie/macro ranges in seconds. Built for Indian
cuisine first (poha, dal tadka, idli sambar…), with Western dishes supported via base datasets.

> 🚧 Work in progress — being built as a production-grade ML system: versioned models,
> automated retraining, CI/CD with model-quality gates, and drift monitoring.

## Demo

> 🎬 Demo GIF coming soon — recorded from `scripts/demo.sh` (add it as `docs/demo.gif`).

**Live staging API:** _coming soon_ · run it yourself in 2 minutes → [Quickstart](#quickstart).

`POST /api/v1/scan/` with a food photo returns a calorie **range**, never fake precision:

```json
{
  "scan_id": "91c70862",
  "model_version": "baseline_v1",
  "needs_confirmation": false,
  "items": [
    {
      "label": "pizza",
      "confidence": 0.90,
      "portion": { "unit": "slice", "grams": 110, "adjustable": true },
      "nutrition": {
        "kcal": { "min": 240, "max": 345 },
        "protein_g": 12.5, "carbs_g": 36.7, "fat_g": 10.7, "source": "USDA"
      }
    }
  ],
  "candidates": [{ "label": "pizza", "confidence": 0.90 }, "…top-3"]
}
```

## Quickstart

```bash
docker compose up -d --build                              # backend + inference + MySQL + Redis
docker compose exec backend python manage.py seed_nutrition
BASE_URL=http://localhost:8000 ./scripts/demo.sh ml/data/raw/food-101/images/pizza/1005649.jpg
```

Deploying to a public staging host? See [docs/DEPLOY.md](docs/DEPLOY.md).

## Status

- **Label set frozen**: 59 classes (Indian dishes + produce + common Western dishes),
  validated by a 5-source data audit ([`ml/labels.yaml`](ml/labels.yaml)).
- **Dataset v1 frozen**: 27,860 images, 58 classes — train 23,122 / val 2,658 /
  test 1,944, deterministic content-hash split ([`ml/manifests/`](ml/manifests/)).
  Thin classes backfilled by web scraping with a zero-shot CLIP junk filter.
- **Nutrition DB seeded**: MySQL schema with all 542 IFCT 2017 foods + USDA FNDDS
  survey foods, every vision class mapped to a food id with household portions
  (katori/piece/glass in grams) — [`backend/db/`](backend/db/).
- **Baseline classifier**: EfficientNetV2-S, **86% top-1 / 97% top-5** on the frozen
  test set, exported to ONNX and served under ~130 ms/image on CPU.
- **Vertical slice working**: authenticated `POST /scan/` runs photo → inference service
  (async `httpx`) → nutrition lookup → calorie range, end to end across the compose stack.
- **CI gate live**: branch protection with required lint + type + test + Docker
  builds; every change lands via PR.
- **Model quality gate**: a CI job blocks any candidate model that regresses
  production (see below).

## Model quality gate (MLOps)

A GitHub Actions job ([`.github/workflows/model-gate.yml`](.github/workflows/model-gate.yml))
enforces the SRS promotion rules on the frozen test set — a candidate is blocked unless it
**does not regress production Top-1** and clears the **Top-5 ≥ 92%** floor (ML-4). For detector
candidates (those reporting `test_map50`), the detector **mAP@50 must not drop > 1 pt** (ML-5);
classifier candidates carry no detector metric and are gated on ML-4 alone. It compares the
metrics each trainer writes, so it runs in CI with no GPU or dataset.

```bash
# gate every candidate in ml/metrics/ against production (baseline_v1.json)
python ml/quality_gate.py

# prove it blocks a worse model / passes a better one (demo fixtures):
python ml/quality_gate.py --candidate ml/metrics/examples/regressed_v1.json   # exit 1, BLOCKED
python ml/quality_gate.py --candidate ml/metrics/examples/promoted_v1.json     # exit 0, PASS
```

Trigger it on a specific candidate from the Actions tab (**Run workflow → candidate**) to get a
blocked/passed pipeline run.

<!-- TODO: screenshot of a blocked vs passed model-quality-gate run -->

## Monitoring & drift (MLOps)

Both services expose Prometheus metrics at `/metrics` (NFR-8): request rate, error rate and
latency, plus — the ML signal — a **top-1 confidence histogram** on the inference service. An
opt-in Grafana stack visualizes them:

```bash
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up
# Grafana http://localhost:3000 (anonymous) — "NutriScan" dashboard auto-provisioned
```

**Drift detection (ML-8)** — `ml/drift_report.py` compares a current window of predictions
against a reference distribution using PSI on the class mix plus a mean-confidence drop check,
and alerts (exit 1) when either crosses threshold. Simulate a festival-season dessert surge:

```bash
python ml/drift_report.py \
  --reference ml/metrics/examples/drift_reference.json \
  --current   ml/metrics/examples/drift_current_desserts.json
# -> PSI 15.1 >= 0.25 + mean-confidence drop -0.16 -> DRIFT DETECTED (exit 1)
```

<!-- TODO: Grafana dashboard + drift-alert screenshots -->

## Why

Single-image calorie estimation has irreducible error (hidden oil, sauces, density), and most
food-recognition models are trained on Western dishes. NutriScan tackles both: nutrition is
always shown as a **range with a confidence indicator** (never fake precision), and the model
is fine-tuned on Indian food with a user-feedback loop that feeds retraining.

## Architecture

*(diagram coming soon)*

```
[React Native App]
   │  HTTPS (JWT)
   ▼
[DRF Async API ── MySQL / Redis]
   ├──► [ML Inference Service (FastAPI / ONNX)] — classifier + detector + portion estimator
   ├──► [OCR + Barcode Service] ──► Open Food Facts / cache
   └──► [Nutrition Resolver] ──► IFCT / USDA tables (MySQL)

[Retraining pipeline] → [MLflow Registry] → CI/CD quality gate → deploy
[Drift & latency monitoring] ← prediction logs
```

## Stack

| Layer | Tech |
|---|---|
| Mobile | React Native (Expo) + TypeScript |
| API | Django 5 + DRF (async views, ASGI/Uvicorn), JWT auth |
| Inference | FastAPI + ONNX Runtime (INT8-quantized) |
| Models | EfficientNetV2-S / ViT-S classifier, YOLOv8-s detector |
| Data | MySQL 8, Redis 7, IFCT 2017 + USDA FDC nutrition tables |
| MLOps | MLflow, DVC, Evidently, Prometheus + Grafana |
| CI/CD | GitHub Actions with model-quality gates |

## Repo layout

```
backend/    Django REST API (accounts, scans, nutrition, logs)
inference/  FastAPI model-serving microservice
mobile/     React Native app
ml/         Training pipelines, notebooks, dataset tooling
infra/      Docker, compose, CI/CD, deployment
docs/       SRS, build plan, design reference
tests/      Repo-level tests
```

## Development setup

Requires Python ≥ 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync            # create venv + install dev tooling
uv run pre-commit install
uv run pytest      # run tests
uv run ruff check  # lint
uv run mypy .      # typecheck
```

## Design

The app follows a warm sage-green & cream design system — see
[docs/design/DESIGN.md](docs/design/DESIGN.md) and the screen cards in `docs/design/`.

## Docs

- [Software Requirements Specification](docs/SRS.md)
- [Build plan](docs/BUILD_PLAN.md)
