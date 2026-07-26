# Retraining pipeline (ML-9)

The "system that improves itself" loop. It runs **monthly** (or on demand after a
[drift alert](../ml/drift_report.py)) and turns user feedback into a vetted candidate
model — but a candidate only ships if it clears the [quality gate](../ml/quality_gate.py).

```text
 corrections (FR-16)      dataset vNext        candidate           promotion
 ┌──────────────┐  1   ┌───────────────┐  2  ┌──────────┐  3  ┌──────────────┐
 │ export_feedback│ ──▶ │ prepare_data  │ ──▶ │train_fine│ ──▶ │ quality_gate │─┐
 └──────────────┘      └───────────────┘     │  tune    │     └──────────────┘ │
   consent-gated         (needs images)      └──────────┘        pass │ block  │
                                               (needs GPU)            ▼        ▼
                                                              MLflow register  stop
                                                              + 10%→100% CD
```

Orchestrator: [`ml/retrain_pipeline.py`](../ml/retrain_pipeline.py). CI:
[`.github/workflows/retrain.yml`](../.github/workflows/retrain.yml) (cron + `workflow_dispatch`).

## Running it end-to-end

1. **Ingest corrections** (needs the DB). Consent-gated (`data_consent`, NFR-5):
   ```bash
   docker compose exec backend python manage.py export_feedback --out ml/feedback/corrections.json
   ```
2. **Build dataset vNext** — merge the corrected images into the manifests and re-run
   `ml/prepare_data.py` to cut a new versioned split. *Needs the consented images stored*
   (v1 keeps only the correction signal, not the images — a schema/storage extension).
3. **Train the candidate** on a GPU via [`ml/notebooks/train_finetune_colab.ipynb`](../ml/notebooks/train_finetune_colab.ipynb)
   → writes `ml/metrics/<candidate>_v1.json`.
4. **Gate** — the orchestrator runs `quality_gate.py`; a candidate that regresses
   production Top-1 or misses the Top-5 floor is **blocked** and never advances:
   ```bash
   python ml/retrain_pipeline.py --corrections ml/feedback/corrections.json \
                                 --candidate ml/metrics/<candidate>_v1.json
   ```
5. **Register + roll out** — on PASS, register in MLflow and stage the rollout 10% → 100%
   through CD.

## Trigger on drift

The Day-24 drift job exits non-zero when the predicted-class mix or mean confidence shifts
(ML-8). Wire that alert to dispatch this workflow (`gh workflow run retrain-pipeline.yml`) so a
festival-season distribution shift kicks off a retraining cycle automatically.

**Scheduled / drift-triggered runs are _pre-gate_**: with no candidate yet trained, the workflow
runs stages 1–2 and reports "no candidate to gate this run" (it never claims a promotion). Once the
GPU training (stage 3) has produced `ml/metrics/<candidate>_v1.json`, dispatch the workflow with
that `candidate` input — or run the orchestrator locally with `--candidate` — to actually gate and
promote it.

Stages 2, 3 and 5 depend on stored images / a GPU / an MLflow registry + CD — see
[`docs/DEPLOY.md`](DEPLOY.md). Stages 1 and 4 run anywhere, so the gate that protects
production is always exercised.
