"""Prometheus instrumentation for the inference service (NFR-8 observability).

Latency, request/error counts, and — the ML-relevant signal — a histogram of
top-1 prediction confidence. The confidence distribution is what a drift job
watches: if it drifts low or the predicted-class mix shifts, the model may be
seeing out-of-distribution food (ML-8).
"""

from prometheus_client import Counter, Histogram

PREDICT_LATENCY = Histogram(
    "inference_predict_seconds",
    "End-to-end /predict latency in seconds",
    buckets=(0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 1.0, 2.0),
)
PREDICT_REQUESTS = Counter(
    "inference_predict_requests_total",
    "Total /predict requests by outcome",
    ["outcome"],  # ok | invalid_image | error
)
PREDICT_CONFIDENCE = Histogram(
    "inference_predict_confidence",
    "Top-1 prediction confidence",
    buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.55, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0),
)
PREDICT_REGIONS = Histogram(
    "inference_predict_regions_returned",
    "Multi-item food regions returned per image (single-item scans record 0)",
    buckets=(0, 1, 2, 3, 4),
)
