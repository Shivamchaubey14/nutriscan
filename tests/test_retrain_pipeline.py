"""The retraining pipeline orchestrator (ML-9) — gate integration + exit codes."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parent.parent


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "retrain_pipeline", ROOT / "ml" / "retrain_pipeline.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pipeline = _load_module()
PROD = ROOT / "ml" / "metrics" / "baseline_v1.json"


def test_ingest_counts_corrections(tmp_path: Path) -> None:
    manifest = tmp_path / "corrections.json"
    manifest.write_text(json.dumps({"correction_total": 7, "consented_users": 3}), "utf-8")
    assert pipeline.ingest(manifest) == 7


def test_ingest_missing_manifest_is_zero(tmp_path: Path) -> None:
    assert pipeline.ingest(tmp_path / "nope.json") == 0


def test_gate_passes_better_candidate() -> None:
    assert pipeline.gate(ROOT / "ml/metrics/examples/promoted_v1.json", PROD) is True


def test_gate_blocks_worse_candidate() -> None:
    assert pipeline.gate(ROOT / "ml/metrics/examples/regressed_v1.json", PROD) is False


def test_gate_returns_none_without_candidate() -> None:
    assert pipeline.gate(None, PROD) is None


def test_main_no_candidate_exits_zero_without_claiming_promotion(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["retrain_pipeline.py"])
    assert pipeline.main() == 0
    assert "no candidate to gate" in capsys.readouterr().out


def test_main_blocks_regressed_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    argv = [
        "retrain_pipeline.py",
        "--candidate",
        str(ROOT / "ml/metrics/examples/regressed_v1.json"),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    assert pipeline.main() == 1


def test_main_promotes_better_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    argv = [
        "retrain_pipeline.py",
        "--candidate",
        str(ROOT / "ml/metrics/examples/promoted_v1.json"),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    assert pipeline.main() == 0
