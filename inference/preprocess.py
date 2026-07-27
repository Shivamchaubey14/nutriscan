"""Image preprocessing for the ONNX classifier — no torch at runtime.

Uses only PIL + numpy so the inference image stays small: resize the shorter side
to the model's input size, center-crop, scale to [0,1], normalize.

The geometry and normalization are NOT hardcoded to one backbone — they are read
from ``models/preprocess.json``, the sidecar ``inference/export_onnx.py`` writes
next to the exported graph. That matters because the fine-tune bake-off can pick
either backbone and they disagree: EfficientNetV2-S wants 384px + ImageNet
mean/std, ViT-S wants 224px + 0.5/0.5. Serving one with the other's transform
silently degrades accuracy rather than failing.

When no sidecar exists (the Day-8 baseline export predates it) the EffV2-S
defaults apply, which is what those models were exported with.
"""

import io
import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

MODELS_DIR = Path(__file__).parent / "models"

DEFAULT_SIZE = 384
DEFAULT_MEAN = (0.485, 0.456, 0.406)
DEFAULT_STD = (0.229, 0.224, 0.225)


@dataclass(frozen=True)
class PreprocessConfig:
    """Resize/crop size and per-channel normalization the exported model expects."""

    size: int
    mean: np.ndarray
    std: np.ndarray


def _validate(size: int, mean: list[float], std: list[float]) -> PreprocessConfig:
    if size <= 0:
        raise ValueError(f"preprocess input_size must be positive, got {size}")
    if len(mean) != 3 or len(std) != 3:
        raise ValueError(f"preprocess mean/std must have 3 channels, got {len(mean)}/{len(std)}")
    if any(s == 0 for s in std):
        raise ValueError("preprocess std must be non-zero in every channel")
    return PreprocessConfig(
        size=size,
        mean=np.array(mean, dtype=np.float32),
        std=np.array(std, dtype=np.float32),
    )


def load_config(path: Path | None = None) -> PreprocessConfig:
    """Load the exporter's sidecar; fall back to the EffV2-S defaults when absent.

    A malformed sidecar raises instead of falling back — silently serving the
    wrong transform is the failure mode this file exists to prevent.
    """
    if path is None:
        path = Path(
            os.environ.get("INFERENCE_PREPROCESS_PATH", str(MODELS_DIR / "preprocess.json"))
        )
    if not path.exists():
        return _validate(DEFAULT_SIZE, list(DEFAULT_MEAN), list(DEFAULT_STD))
    cfg = json.loads(path.read_text(encoding="utf-8"))
    return _validate(int(cfg["input_size"]), list(cfg["mean"]), list(cfg["std"]))


CONFIG = load_config()
# Kept as module-level names for callers/tests that only need the geometry.
SIZE = CONFIG.size
MEAN = CONFIG.mean
STD = CONFIG.std


def preprocess_image(img: Image.Image, config: PreprocessConfig | None = None) -> np.ndarray:
    """Transform an RGB PIL image to a normalized (1, 3, size, size) float32 NCHW batch."""
    cfg = config or CONFIG
    size = cfg.size
    img = img.convert("RGB")
    w, h = img.size
    scale = size / min(w, h)
    img = img.resize((round(w * scale), round(h * scale)), Image.Resampling.BILINEAR)
    rw, rh = img.size
    left, top = (rw - size) // 2, (rh - size) // 2
    img = img.crop((left, top, left + size, top + size))
    arr = np.asarray(img, dtype=np.float32) / 255.0
    arr = (arr - cfg.mean) / cfg.std
    arr = arr.transpose(2, 0, 1)  # HWC -> CHW
    batch: np.ndarray = arr[np.newaxis, :].astype(np.float32)
    return batch


def preprocess(data: bytes, config: PreprocessConfig | None = None) -> np.ndarray:
    """Decode image bytes to a normalized (1, 3, size, size) float32 NCHW batch."""
    with Image.open(io.BytesIO(data)) as im:
        return preprocess_image(im, config)
