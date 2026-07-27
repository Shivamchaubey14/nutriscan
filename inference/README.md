# Inference service

FastAPI microservice that turns a food photo into ranked labels + confidences.
The runtime is **torch-free** — onnxruntime + PIL + numpy — so the image stays
small. The heavy torch/onnx tooling is only used offline to produce the model.

## Endpoints

| Method | Path       | Purpose                                             |
|--------|------------|-----------------------------------------------------|
| GET    | `/health`  | Liveness + whether the classifier / detector loaded |
| POST   | `/predict` | `multipart/form-data` image → top-k labels + scores |

```bash
curl -s -X POST http://localhost:8001/predict -F "image=@plate.jpg"
# {"model_version":"baseline_v1","predictions":[{"label":"pizza","confidence":0.90}, ...],"regions":[]}
```

## Multi-item detection (FR-2)

A photo with several dishes (a thali) needs one label *per dish*. We have no
bounding-box annotations for our 58 classes, so v1 does **not** fine-tune a
detector: a stock COCO **YOLOv8n** proposes food-shaped regions (bowl, cup,
pizza, fruit…) and the classifier names the dish inside each crop. When 2+
regions are found, `/predict` adds a `regions` array (box + score + per-crop
`predictions`); the backend turns those into a multi-item scan. Capped at 4
items/frame (SRS risk table). With a single region, behaviour is unchanged.

The detector ONNX is git-ignored and optional — without it the service runs in
single-item mode. Produce it (COCO-pretrained, no training) with:

```bash
uv run python ml/export_detector.py   # -> inference/models/detector_v1.onnx (~13 MB)
```

Override its path with `INFERENCE_DETECTOR_PATH`.

## Producing the model (offline)

The ONNX weights are git-ignored (~77 MB). Regenerate them from the baseline
checkpoint (`ml/models/baseline_v1.pt`):

```bash
uv run python inference/export_onnx.py    # -> inference/models/classifier_v1.onnx (+ classes.json, preprocess.json)
uv run python inference/quantize.py       # -> classifier_v1.int8.onnx (INT8)
uv run python inference/benchmark.py      # -> inference/benchmark.json
```

The exporter also takes a fine-tuned checkpoint from the GPU bake-off
(`ml/train_finetune.py`), reassembling the full timm backbone instead of the
frozen-backbone-plus-head baseline:

```bash
uv run python inference/export_onnx.py --checkpoint ml/models/vits_v1.pt
```

**Preprocessing travels with the model.** The two candidate backbones disagree —
EfficientNetV2-S wants 384 px + ImageNet mean/std, ViT-S wants 224 px + 0.5/0.5 —
and feeding a model the wrong transform quietly costs accuracy instead of
erroring. So the exporter reads the transform off the model's own config and
writes it to `models/preprocess.json`, which `inference/preprocess.py` loads at
import (override with `INFERENCE_PREPROCESS_PATH`). **Deploy that file alongside
the `.onnx`.** Without it the service falls back to the EffV2-S defaults, which
is correct for the Day-8 baseline export that predates the sidecar.

## Latency & the fp32 vs INT8 decision

Measured on CPU, single 384×384 image (`inference/benchmark.json`):

| model | mean     | p95      | size  |
|-------|----------|----------|-------|
| fp32  | ~128 ms  | ~150 ms  | 77 MB |
| INT8  | ~2310 ms | ~3750 ms | 20 MB |

Dynamic INT8 quantization made this **conv-heavy EfficientNetV2 backbone ~18×
slower** — onnxruntime lacks fast int8 convolution kernels on this CPU, so the
QDQ overhead dominates. fp32 already clears the 300 ms target, so **the service
serves fp32**; the INT8 path stays for reference and for hardware with VNNI/int8
conv support. Override the choice with `INFERENCE_MODEL_PATH`.

## Run

```bash
docker compose up --build inference   # http://localhost:8001
```
