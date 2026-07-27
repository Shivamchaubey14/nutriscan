"""Tests for the torch-free inference preprocessing."""

import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from inference.preprocess import (
    DEFAULT_SIZE,
    SIZE,
    load_config,
    preprocess,
)


def _jpeg(w: int, h: int, color: tuple[int, int, int] = (120, 60, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG")
    return buf.getvalue()


def test_output_shape_and_dtype() -> None:
    out = preprocess(_jpeg(640, 480))
    assert out.shape == (1, 3, SIZE, SIZE)
    assert out.dtype == np.float32


def test_handles_non_square_and_normalizes() -> None:
    out = preprocess(_jpeg(300, 900))
    # ImageNet-normalized values land in a small range around zero, not [0, 1].
    assert -3.0 < float(out.min()) < 3.0
    assert -3.0 < float(out.max()) < 3.0


def test_rejects_garbage_bytes() -> None:
    try:
        preprocess(b"not an image")
    except Exception:
        return
    raise AssertionError("expected preprocess to reject non-image bytes")


def _write_sidecar(path: Path, **overrides: object) -> Path:
    cfg = {"input_size": 224, "mean": [0.5, 0.5, 0.5], "std": [0.5, 0.5, 0.5]} | overrides
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


def test_missing_sidecar_falls_back_to_effv2s_defaults(tmp_path: Path) -> None:
    """Sidecar-less exports (the Day-8 baseline) keep the 384px/ImageNet transform."""
    cfg = load_config(tmp_path / "absent.json")
    assert cfg.size == DEFAULT_SIZE
    assert cfg.mean == pytest.approx([0.485, 0.456, 0.406])


def test_sidecar_drives_size_and_normalization(tmp_path: Path) -> None:
    """A ViT-S sidecar makes the service emit 224px batches with 0.5 normalization."""
    cfg = load_config(_write_sidecar(tmp_path / "preprocess.json"))
    assert cfg.size == 224
    assert cfg.std == pytest.approx([0.5, 0.5, 0.5])

    out = preprocess(_jpeg(640, 480), cfg)
    assert out.shape == (1, 3, 224, 224)
    # A mid-grey-ish JPEG under 0.5/0.5 normalization stays inside [-1, 1].
    assert float(out.min()) >= -1.0
    assert float(out.max()) <= 1.0


@pytest.mark.parametrize(
    "overrides",
    [
        {"input_size": 0},
        {"mean": [0.5, 0.5]},
        {"std": [0.5, 0.0, 0.5]},
    ],
)
def test_malformed_sidecar_raises(tmp_path: Path, overrides: dict[str, object]) -> None:
    """A bad sidecar fails loudly — silently serving the wrong transform is the bug to avoid."""
    path = _write_sidecar(tmp_path / "preprocess.json", **overrides)
    with pytest.raises(ValueError):
        load_config(path)
