"""Predicted-class distribution drift (SRS ML-8) — Evidently-style, stdlib only.

Compares a current window of predictions against a reference distribution with
the Population Stability Index (PSI) on the class mix, plus a mean-confidence
drop check. Alerts (exit 1) when either crosses its threshold — the signal that
the model is seeing out-of-distribution food (e.g. festival-season sweets), so
the retraining pipeline (ML-9) should run.

Input JSON (reference and current): {"classes": {label: count, ...},
"mean_confidence": float}. In production these come from aggregated prediction
logs; the confidence histogram is exported by the inference service (/metrics).

    uv run python ml/drift_report.py --reference ref.json --current week.json
"""

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

PSI_THRESHOLD = 0.25  # >0.25 = significant distribution shift (industry rule of thumb)
CONFIDENCE_DROP = 0.07  # mean top-1 confidence falling this far = drift
EPS = 1e-6


def _validate(counts: dict[str, float], which: str) -> None:
    if not counts:
        raise ValueError(f"{which} distribution is empty")
    for label, value in counts.items():
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{which} count for {label!r} is not a finite, non-negative number")
    if sum(counts.values()) <= 0:
        raise ValueError(f"{which} distribution has a zero total (no predictions)")


def _proportions(counts: dict[str, float]) -> dict[str, float]:
    total = sum(counts.values())
    return {label: value / total for label, value in counts.items()}


def population_stability_index(
    reference: dict[str, float], current: dict[str, float]
) -> tuple[float, dict[str, float]]:
    """PSI plus each class's contribution (bigger = shifted more)."""
    _validate(reference, "reference")
    _validate(current, "current")
    ref, cur = _proportions(reference), _proportions(current)
    contributions: dict[str, float] = {}
    psi = 0.0
    for label in set(ref) | set(cur):
        r = max(ref.get(label, 0.0), EPS)
        c = max(cur.get(label, 0.0), EPS)
        term = (c - r) * math.log(c / r)
        contributions[label] = term
        psi += term
    return psi, contributions


def evaluate(
    reference: dict[str, Any],
    current: dict[str, Any],
    psi_threshold: float = PSI_THRESHOLD,
    conf_drop: float = CONFIDENCE_DROP,
) -> dict[str, Any]:
    psi, contributions = population_stability_index(reference["classes"], current["classes"])
    ref_conf, cur_conf = reference.get("mean_confidence"), current.get("mean_confidence")
    conf_delta = cur_conf - ref_conf if ref_conf is not None and cur_conf is not None else None

    alerts: list[str] = []
    if psi >= psi_threshold:
        top = sorted(contributions, key=lambda k: contributions[k], reverse=True)[:3]
        alerts.append(
            f"class-distribution drift: PSI {psi:.3f} >= {psi_threshold} (top: {', '.join(top)})"
        )
    if conf_delta is not None and conf_delta <= -conf_drop:
        alerts.append(f"mean-confidence drop: {conf_delta:+.3f} (<= -{conf_drop})")

    return {
        "psi": round(psi, 4),
        "confidence_delta": round(conf_delta, 4) if conf_delta is not None else None,
        "alerts": alerts,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--psi-threshold", type=float, default=PSI_THRESHOLD)
    args = parser.parse_args()

    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    current = json.loads(args.current.read_text(encoding="utf-8"))
    try:
        report = evaluate(reference, current, psi_threshold=args.psi_threshold)
    except ValueError as exc:
        print(f"::error::invalid drift input: {exc}")
        return 2
    print(json.dumps(report, indent=2))

    if report["alerts"]:
        for alert in report["alerts"]:
            print(f"::warning::DRIFT {alert}")
        print("\nDRIFT DETECTED - trigger the retraining pipeline (ML-8/ML-9).")
        return 1
    print("\nno significant drift.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
