"""Prometheus metrics + middleware for the backend (NFR-8 observability).

A small hand-rolled middleware (no extra framework) times every request and
counts them by method + status, so Prometheus can scrape request rate, error
rate and latency. The ML-specific signals (confidence, per-region counts) live
on the inference service; this covers the API tier.
"""

import time
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

REQUESTS = Counter(
    "django_http_requests_total",
    "HTTP requests by method and status",
    ["method", "status"],
)
LATENCY = Histogram(
    "django_http_request_seconds",
    "HTTP request latency in seconds",
    ["method"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)


class MetricsMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path == "/metrics/":  # don't measure the scrape itself
            return self.get_response(request)
        started = time.perf_counter()
        response = self.get_response(request)
        LATENCY.labels(method=request.method or "?").observe(time.perf_counter() - started)
        REQUESTS.labels(method=request.method or "?", status=str(response.status_code)).inc()
        return response


def metrics_view(request: HttpRequest) -> HttpResponse:
    return HttpResponse(generate_latest(), content_type=CONTENT_TYPE_LATEST)
