"""Retraining pipeline (SRS ML-9): the "system that improves itself" loop.

Chains the existing pieces into one runnable DAG, triggered monthly or by a drift
alert (Day 24):

  1. INGEST   export consent-gated feedback corrections (manage.py export_feedback)
  2. DATASET  merge corrections into dataset vNext        [needs stored images -> Colab]
  3. TRAIN    fine-tune a candidate on vNext               [needs GPU -> Colab notebook]
  4. GATE     evaluate the candidate against production    (ml/quality_gate.py)  ← enforced here
  5. REGISTER register in MLflow + staged rollout 10->100  [needs registry + CD]

Stages 2/3/5 need a GPU / stored images / a registry (see docs/RETRAINING.md), so
this orchestrator runs the parts that run anywhere - reporting ingest volume and,
crucially, running the quality GATE on a candidate - and prints exactly what each
delegated stage must do. It exits non-zero if the gate blocks the candidate, so a
regressing model never advances past stage 4.

    uv run python ml/retrain_pipeline.py --candidate ml/metrics/examples/promoted_v1.json
    uv run python ml/retrain_pipeline.py --corrections ml/feedback/corrections.json --candidate ...
"""

import argparse
import json
import sys
from pathlib import Path

ML_DIR = Path(__file__).parent
sys.path.insert(0, str(ML_DIR))
import quality_gate  # noqa: E402  (sibling module, added to path above)

PRODUCTION = ML_DIR / "metrics" / "baseline_v1.json"


def _step(n: int, title: str) -> None:
    """Print a stage banner."""
    print(f"\n=== stage {n}: {title} ===")


def ingest(corrections_path: Path | None) -> int:
    """Stage 1: read the feedback manifest and return the correction count (0 if absent)."""
    _step(1, "ingest feedback corrections (FR-16)")
    if corrections_path and corrections_path.exists():
        data = json.loads(corrections_path.read_text(encoding="utf-8"))
        total = data.get("correction_total", 0)
        print(f"  {total} corrections from {data.get('consented_users', 0)} consenting users")
        return int(total)
    print("  no corrections manifest supplied - run: manage.py export_feedback --out <path>")
    return 0


def delegated(n: int, title: str, how: str) -> None:
    """Announce a stage this orchestrator can't run here and print what must run it."""
    _step(n, title)
    print(f"  [delegated] {how}")


def gate(candidate: Path | None, production: Path) -> bool | None:
    """True = promotable, False = blocked, None = no candidate evaluated."""
    _step(4, "quality gate (ML-4/ML-5) - the promotion barrier")
    if candidate is None:
        print("  no candidate metrics this run (train first) - nothing to gate or promote")
        return None
    prod = quality_gate._load(production)
    failures = quality_gate.evaluate(quality_gate._load(candidate), prod, quality_gate.MIN_TOP5)
    if failures:
        for reason in failures:
            print(f"  BLOCKED: {reason}")
        return False
    print(f"  PASS: {candidate.name} beats production - clear to register")
    return True


def main() -> int:
    """Run the pipeline stages; exit non-zero only when the gate blocks a candidate."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--corrections", type=Path, default=None)
    parser.add_argument("--candidate", type=Path, default=None)
    parser.add_argument("--production", type=Path, default=PRODUCTION)
    args = parser.parse_args()

    print("NutriScan retraining pipeline (ML-9)")
    n_corrections = ingest(args.corrections)
    delegated(
        2,
        "build dataset vNext",
        "merge corrected images into ml/manifests (needs consented stored images); re-run "
        "prepare_data.py to version vNext.",
    )
    delegated(
        3,
        "train candidate",
        "run ml/notebooks/train_finetune_colab.ipynb on a GPU -> ml/metrics/<candidate>_v1.json.",
    )
    promotable = gate(args.candidate, args.production)
    delegated(
        5,
        "register + staged rollout",
        "on PASS: register the candidate in MLflow and roll out 10% -> 100% via CD.",
    )

    if promotable is None:
        verdict = "no candidate to gate this run"
    elif promotable:
        verdict = "candidate PROMOTABLE"
    else:
        verdict = "candidate BLOCKED"
    print(f"\nsummary: {n_corrections} corrections ingested; {verdict}.")
    return 1 if promotable is False else 0


if __name__ == "__main__":
    sys.exit(main())
