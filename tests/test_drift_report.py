"""Unit tests for the ML-8 drift detector (ml/drift_report.py)."""

import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parent.parent


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("drift_report", ROOT / "ml" / "drift_report.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


drift = _load_module()
REFERENCE = {
    "mean_confidence": 0.87,
    "classes": {"dal": 300, "rice": 300, "roti": 200, "samosa": 100, "idli": 100},
}


def test_no_drift_on_similar_distribution() -> None:
    current = {
        "mean_confidence": 0.86,
        "classes": {"dal": 290, "rice": 310, "roti": 205, "samosa": 95, "idli": 100},
    }
    report = drift.evaluate(REFERENCE, current)
    assert report["alerts"] == []
    assert report["psi"] < drift.PSI_THRESHOLD


def test_class_distribution_drift_alerts() -> None:
    current = {
        "mean_confidence": 0.85,
        "classes": {"gulab_jamun": 400, "jalebi": 300, "dal": 20, "rice": 20, "roti": 10},
    }
    report = drift.evaluate(REFERENCE, current)
    assert report["psi"] >= drift.PSI_THRESHOLD
    assert any("class-distribution drift" in a for a in report["alerts"])


def test_confidence_drop_alerts() -> None:
    # Same distribution, but the model got much less sure.
    current = {"mean_confidence": 0.72, "classes": REFERENCE["classes"]}
    report = drift.evaluate(REFERENCE, current)
    assert any("mean-confidence drop" in a for a in report["alerts"])
    assert report["confidence_delta"] < 0


def test_psi_is_zero_for_identical_distribution() -> None:
    psi, _ = drift.population_stability_index(REFERENCE["classes"], REFERENCE["classes"])
    assert psi < 1e-9


def test_dessert_surge_fixture_triggers_drift() -> None:
    import json

    ref = json.loads((ROOT / "ml/metrics/examples/drift_reference.json").read_text("utf-8"))
    cur = json.loads((ROOT / "ml/metrics/examples/drift_current_desserts.json").read_text("utf-8"))
    report = drift.evaluate(ref, cur)
    # Both signals must fire on the simulated surge.
    assert any("class-distribution drift" in a for a in report["alerts"])
    assert any("mean-confidence drop" in a for a in report["alerts"])


def test_empty_or_invalid_distribution_rejected() -> None:
    import pytest

    with pytest.raises(ValueError, match="empty"):
        drift.evaluate({"classes": {}}, {"classes": {"dal": 5}})
    with pytest.raises(ValueError, match="zero total"):
        drift.evaluate({"classes": {"dal": 0}}, {"classes": {"dal": 5}})
    with pytest.raises(ValueError, match="non-negative"):
        drift.evaluate({"classes": {"dal": -3}}, {"classes": {"dal": 5}})
