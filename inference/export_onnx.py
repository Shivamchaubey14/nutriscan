"""Export a trained classifier to ONNX for the torch-free inference service.

Handles the two checkpoint shapes this repo produces:

  * Day-6 baseline (ml/models/baseline_v1.pt) — a linear head on a FROZEN
    torchvision EfficientNetV2-S backbone: ``{"classes", "head"}``.
  * Day 19-20 fine-tune (ml/models/<backbone>_v1.pt) — a FULL timm model:
    ``{"state_dict", "classes", "backbone"}`` with backbone in {effv2s, vits}.

It reassembles the model into one module, exports a single ONNX graph the
inference service runs without torch, and writes two sidecars beside it:
``classes.json`` (output labels) and ``preprocess.json`` (input size + mean/std).

The preprocessing is derived from the model's own config rather than assumed,
because the bake-off backbones disagree — EffV2-S wants 384px + ImageNet
normalization, ViT-S wants 224px + 0.5 — and ``inference/preprocess.py`` reads
the sidecar so a ViT-S winner is served with ViT-S's transform. Serving a
mismatched transform degrades accuracy silently instead of erroring.

Run:  uv run python inference/export_onnx.py                       # baseline
      uv run python inference/export_onnx.py --checkpoint ml/models/effv2s_v1.pt
"""

import argparse
import json
from pathlib import Path
from typing import Any, cast

import torch
from torch import nn
from torchvision.models import (  # type: ignore[import-untyped]
    EfficientNet_V2_S_Weights,
    efficientnet_v2_s,
)

ROOT = Path(__file__).parent.parent
DEFAULT_CHECKPOINT = ROOT / "ml" / "models" / "baseline_v1.pt"
DEFAULT_OUT_DIR = ROOT / "inference" / "models"
WEIGHTS = EfficientNet_V2_S_Weights.IMAGENET1K_V1
FEATURE_DIM = 1280

# timm model names for the fine-tune bake-off. Keep in sync with
# ml/train_finetune.py:BACKBONES (a test asserts they match).
BACKBONES = {
    "effv2s": "tf_efficientnetv2_s.in21k_ft_in1k",
    "vits": "vit_small_patch16_224.augreg_in21k_ft_in1k",
}

# inference/preprocess.py's fallback (what a sidecar-less export is served with).
INFERENCE_SIZE = 384
INFERENCE_MEAN = [0.485, 0.456, 0.406]
INFERENCE_STD = [0.229, 0.224, 0.225]


class BaselineClassifier(nn.Module):
    """Frozen EfficientNetV2-S backbone followed by the Day-6 trained linear head."""

    def __init__(self, num_classes: int) -> None:
        super().__init__()
        backbone = efficientnet_v2_s(weights=WEIGHTS)
        backbone.classifier = nn.Identity()
        self.backbone = backbone
        self.head = nn.Linear(FEATURE_DIM, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return cast(torch.Tensor, self.head(self.backbone(x)))


def _build_baseline(
    checkpoint: dict[str, Any], num_classes: int
) -> tuple[nn.Module, dict[str, Any]]:
    """Reassemble the head-on-frozen-backbone baseline; preprocessing is EffV2-S 384/ImageNet."""
    model = BaselineClassifier(num_classes)
    model.head.load_state_dict(checkpoint["head"])
    preprocess = {"input_size": INFERENCE_SIZE, "mean": INFERENCE_MEAN, "std": INFERENCE_STD}
    return model, preprocess


def _build_finetuned(
    checkpoint: dict[str, Any], num_classes: int
) -> tuple[nn.Module, dict[str, Any]]:
    """Rebuild the fine-tuned timm backbone and read its expected preprocessing from the config."""
    import timm  # dev-only dep; kept lazy so the baseline path doesn't require it

    backbone = checkpoint["backbone"]
    if backbone not in BACKBONES:
        raise SystemExit(f"unknown backbone {backbone!r}; expected one of {list(BACKBONES)}")
    model: nn.Module = timm.create_model(
        BACKBONES[backbone], pretrained=False, num_classes=num_classes
    )
    model.load_state_dict(checkpoint["state_dict"])
    # nn.Module.__getattr__ is typed as Tensor | Module; timm stashes a plain dict here.
    cfg = cast(dict[str, Any], model.pretrained_cfg)
    # Prefer the (larger) eval crop when the config declares one.
    size = int((cfg.get("test_input_size") or cfg["input_size"])[-1])
    preprocess = {"input_size": size, "mean": list(cfg["mean"]), "std": list(cfg["std"])}
    return model, preprocess


def export(checkpoint_path: Path, out_dir: Path) -> dict[str, Any]:
    """Export the checkpoint at ``checkpoint_path`` to ONNX under ``out_dir``; return a summary."""
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    classes: list[str] = checkpoint["classes"]

    if "backbone" in checkpoint:
        model, preprocess = _build_finetuned(checkpoint, len(classes))
    else:
        model, preprocess = _build_baseline(checkpoint, len(classes))
    model.eval()

    out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = out_dir / "classifier_v1.onnx"
    size = int(preprocess["input_size"])
    dummy = torch.randn(1, 3, size, size)
    torch.onnx.export(
        model,
        (dummy,),
        str(onnx_path),
        input_names=["input"],
        output_names=["logits"],
        dynamic_axes={"input": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    (out_dir / "classes.json").write_text(json.dumps(classes, indent=2) + "\n", encoding="utf-8")
    preprocess_path = out_dir / "preprocess.json"
    preprocess_path.write_text(json.dumps(preprocess, indent=2) + "\n", encoding="utf-8")

    print(f"exported {onnx_path} ({onnx_path.stat().st_size // 1024} KB), {len(classes)} classes")
    print(
        f"  preprocessing: {size}px, mean={preprocess['mean']}, std={preprocess['std']}"
        f" -> {preprocess_path.name}",
        flush=True,
    )
    if (
        size != INFERENCE_SIZE
        or preprocess["mean"] != INFERENCE_MEAN
        or preprocess["std"] != INFERENCE_STD
    ):
        print(
            "  NOTE: this differs from the service default (384px, ImageNet norm); the "
            "inference service reads preprocess.json, so deploy it alongside the model."
        )
    return {
        "classes": classes,
        "preprocess": preprocess,
        "onnx_path": str(onnx_path),
        "preprocess_path": str(preprocess_path),
    }


def main() -> None:
    """Parse CLI args and export the selected checkpoint."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()
    export(args.checkpoint, args.out_dir)


if __name__ == "__main__":
    main()
