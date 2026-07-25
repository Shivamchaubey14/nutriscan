"""Model quality gate (SRS ML-4 / ML-5) — blocks a regressing model in CI.

A candidate model is only promotable if, on the FROZEN test set, it does not
regress against the current production model:

  ML-4: candidate Top-1 >= production Top-1  AND  candidate Top-5 >= MIN_TOP5
  ML-5: detector mAP@50 does not drop by more than MAP50_TOLERANCE

The scores come from the metrics JSON each trainer writes (train_baseline.py /
train_finetune.py evaluate on the frozen test set), so the gate runs in CI with
no GPU or dataset — it enforces the numbers the offline evaluation produced.

Production reference: ml/metrics/baseline_v1.json. Candidates: every other
ml/metrics/*_v1.json (or pass --candidate explicitly). Exits non-zero — failing
the build — if any candidate regresses.

    uv run python ml/quality_gate.py
    uv run python ml/quality_gate.py --candidate ml/metrics/effv2s_v1.json
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

METRICS_DIR = Path(__file__).parent / "metrics"
PRODUCTION = METRICS_DIR / "baseline_v1.json"
MIN_TOP5 = 0.92  # ML-4 absolute floor on the frozen holdout
MAP50_TOLERANCE = 0.01  # ML-5: at most a 1-point mAP@50 drop


def _load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def evaluate(candidate: dict[str, Any], production: dict[str, Any], min_top5: float) -> list[str]:
    """Return a list of gate failures (empty = the candidate is promotable)."""
    failures: list[str] = []

    top1, prod_top1 = candidate.get("test_top1"), production.get("test_top1")
    if top1 is None:
        failures.append("candidate has no test_top1")
    elif prod_top1 is not None and top1 < prod_top1:
        failures.append(f"ML-4 Top-1 regressed: {top1:.4f} < production {prod_top1:.4f}")

    top5 = candidate.get("test_top5")
    if top5 is None:
        failures.append("candidate has no test_top5")
    elif top5 < min_top5:
        failures.append(f"ML-4 Top-5 below floor: {top5:.4f} < {min_top5:.2f}")

    # ML-5 applies to *detector* promotions: only when production reports a
    # mAP@50 (classifier candidates like baseline/effv2s/vits carry none and are
    # gated on ML-4 alone). A detector candidate must then report one too.
    map50, prod_map50 = candidate.get("test_map50"), production.get("test_map50")
    if prod_map50 is not None:
        if map50 is None:
            failures.append("ML-5 requires test_map50 for detector promotion; candidate has none")
        elif map50 < prod_map50 - MAP50_TOLERANCE:
            failures.append(f"ML-5 mAP@50 regressed >1pt: {map50:.4f} < {prod_map50:.4f}")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--production", type=Path, default=PRODUCTION)
    parser.add_argument("--candidate", type=Path, action="append", dest="candidates")
    parser.add_argument("--min-top5", type=float, default=MIN_TOP5)
    args = parser.parse_args()

    if not args.production.exists():
        print(f"::error::production metrics not found: {args.production}")
        return 1
    production = _load(args.production)

    candidates = args.candidates or [
        p for p in sorted(METRICS_DIR.glob("*_v1.json")) if p.resolve() != args.production.resolve()
    ]
    if not candidates:
        print("no candidate models to gate — nothing to promote, passing.")
        return 0

    blocked = False
    for path in candidates:
        failures = evaluate(_load(path), production, args.min_top5)
        if failures:
            blocked = True
            print(f"::error::BLOCKED {path.name}:")
            for reason in failures:
                print(f"  - {reason}")
        else:
            print(f"PASS {path.name}: promotable (Top-1/Top-5 meet the gate)")

    if blocked:
        print("\nquality gate FAILED - a candidate regresses production; promotion blocked.")
        return 1
    print("\nquality gate passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
