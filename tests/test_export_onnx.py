"""ONNX export for the classifier — the fine-tuned (Day 19-20) checkpoint format.

The baseline path needs the gitignored ml/models/baseline_v1.pt, so it isn't
exercised in CI; the fine-tuned path is fully covered by synthesizing a checkpoint
in train_finetune.py's on-disk format (no external files, no network).
"""

import importlib.util
import io
import json
from pathlib import Path
from types import ModuleType

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
import pytest
import timm
import torch
from PIL import Image

from inference.preprocess import load_config, preprocess

ROOT = Path(__file__).parent.parent


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


export_onnx = _load(ROOT / "inference" / "export_onnx.py", "export_onnx")


def test_backbones_match_trainer() -> None:
    """The exporter's backbone map must not drift from the trainer's."""
    trainer = _load(ROOT / "ml" / "train_finetune.py", "train_finetune")
    assert export_onnx.BACKBONES == trainer.BACKBONES


def test_export_finetuned_vits(tmp_path: Path) -> None:
    """A ViT-S fine-tune exports, reports 224px/0.5 preprocessing, and runs in ORT."""
    classes = ["idli", "dosa", "samosa"]
    model = timm.create_model(
        export_onnx.BACKBONES["vits"], pretrained=False, num_classes=len(classes)
    )
    ckpt = tmp_path / "vits_v1.pt"
    torch.save({"state_dict": model.state_dict(), "classes": classes, "backbone": "vits"}, ckpt)

    out_dir = tmp_path / "models"
    summary = export_onnx.export(ckpt, out_dir)

    # ViT-S needs 224px + 0.5 normalization, i.e. NOT the inference default (384/ImageNet).
    assert summary["preprocess"]["input_size"] == 224
    assert summary["preprocess"]["mean"] == pytest.approx([0.5, 0.5, 0.5])

    onnx_path = out_dir / "classifier_v1.onnx"
    assert onnx_path.exists()
    assert json.loads((out_dir / "classes.json").read_text()) == classes

    sess = ort.InferenceSession(str(onnx_path))
    x = np.random.randn(1, 3, 224, 224).astype(np.float32)
    (logits,) = sess.run(None, {"input": x})
    assert logits.shape == (1, len(classes))


def test_export_sidecar_feeds_the_service(tmp_path: Path) -> None:
    """The exported preprocess.json is what inference/preprocess.py loads — end to end."""
    classes = ["idli", "dosa"]
    model = timm.create_model(
        export_onnx.BACKBONES["vits"], pretrained=False, num_classes=len(classes)
    )
    ckpt = tmp_path / "vits_v1.pt"
    torch.save({"state_dict": model.state_dict(), "classes": classes, "backbone": "vits"}, ckpt)

    out_dir = tmp_path / "models"
    summary = export_onnx.export(ckpt, out_dir)

    cfg = load_config(Path(summary["preprocess_path"]))
    assert cfg.size == 224

    # The batch the service builds must be accepted by the graph that was exported.
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (120, 60, 30)).save(buf, "JPEG")
    batch = preprocess(buf.getvalue(), cfg)
    sess = ort.InferenceSession(str(out_dir / "classifier_v1.onnx"))
    (logits,) = sess.run(None, {"input": batch})
    assert logits.shape == (1, len(classes))


def test_export_rejects_unknown_backbone(tmp_path: Path) -> None:
    """An unrecognized backbone tag fails loudly rather than exporting a mismatched graph."""
    ckpt = tmp_path / "bogus_v1.pt"
    torch.save({"state_dict": {}, "classes": ["a"], "backbone": "resnet999"}, ckpt)
    with pytest.raises(SystemExit):
        export_onnx.export(ckpt, tmp_path / "out")
