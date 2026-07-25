"""Unit tests for the ML-4/ML-5 model quality gate (ml/quality_gate.py)."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parent.parent


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("quality_gate", ROOT / "ml" / "quality_gate.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load_module()
PROD = {"test_top1": 0.86, "test_top5": 0.97}


def test_better_candidate_passes() -> None:
    candidate = {"test_top1": 0.88, "test_top5": 0.98}
    assert gate.evaluate(candidate, PROD, gate.MIN_TOP5) == []


def test_equal_top1_passes() -> None:
    # ML-4 is ">=" production Top-1, so a tie is promotable.
    assert gate.evaluate({"test_top1": 0.86, "test_top5": 0.97}, PROD, gate.MIN_TOP5) == []


def test_top1_regression_blocks() -> None:
    failures = gate.evaluate({"test_top1": 0.84, "test_top5": 0.97}, PROD, gate.MIN_TOP5)
    assert len(failures) == 1
    assert "Top-1 regressed" in failures[0]


def test_low_top5_blocks() -> None:
    failures = gate.evaluate({"test_top1": 0.90, "test_top5": 0.90}, PROD, gate.MIN_TOP5)
    assert any("Top-5 below floor" in f for f in failures)


def test_map50_regression_blocks() -> None:
    prod = {**PROD, "test_map50": 0.60}
    candidate = {"test_top1": 0.90, "test_top5": 0.97, "test_map50": 0.58}  # 2pt drop
    assert any("mAP@50 regressed" in f for f in gate.evaluate(candidate, prod, gate.MIN_TOP5))


def test_detector_candidate_must_report_map50() -> None:
    # Production is a detector (has mAP@50) but the candidate omits it -> blocked.
    prod = {**PROD, "test_map50": 0.60}
    failures = gate.evaluate({"test_top1": 0.9, "test_top5": 0.97}, prod, gate.MIN_TOP5)
    assert any("requires test_map50" in f for f in failures)


def test_classifier_candidate_skips_ml5() -> None:
    # Production has no mAP@50 (classifier) -> ML-5 is not applied, candidate passes.
    assert gate.evaluate({"test_top1": 0.88, "test_top5": 0.98}, PROD, gate.MIN_TOP5) == []


def test_missing_scores_block() -> None:
    failures = gate.evaluate({}, PROD, gate.MIN_TOP5)
    assert any("no test_top1" in f for f in failures)
    assert any("no test_top5" in f for f in failures)


def test_main_passes_with_no_candidates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prod = tmp_path / "baseline_v1.json"
    prod.write_text(json.dumps(PROD), encoding="utf-8")
    monkeypatch.setattr(gate, "METRICS_DIR", tmp_path)  # only the production file lives here
    monkeypatch.setattr(sys, "argv", ["quality_gate.py", "--production", str(prod)])
    assert gate.main() == 0


def test_main_blocks_bad_candidate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prod = tmp_path / "baseline_v1.json"
    prod.write_text(json.dumps(PROD), encoding="utf-8")
    bad = tmp_path / "bad_v1.json"
    bad.write_text(json.dumps({"test_top1": 0.5, "test_top5": 0.6}), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["quality_gate.py", "--production", str(prod), "--candidate", str(bad)],
    )
    assert gate.main() == 1
