"""The backend Prometheus /metrics endpoint (NFR-8)."""

import pytest
from rest_framework.test import APIClient


def _get_200_count(metrics_text: str) -> float:
    for line in metrics_text.splitlines():
        if line.startswith('django_http_requests_total{method="GET",status="200"}'):
            return float(line.rsplit(" ", 1)[1])
    return 0.0


@pytest.mark.django_db
def test_metrics_endpoint_counts_requests() -> None:
    client = APIClient()
    before = _get_200_count(client.get("/metrics/").content.decode())
    assert client.get("/health/").status_code == 200  # a counted GET 200
    resp = client.get("/metrics/")
    assert resp.status_code == 200
    assert "text/plain" in resp["content-type"]
    body = resp.content.decode()
    assert "django_http_request_seconds" in body
    assert _get_200_count(body) >= before + 1


@pytest.mark.django_db
def test_metrics_endpoint_is_public() -> None:
    # Scrapers hit it without auth; it must not require a JWT.
    assert APIClient().get("/metrics/").status_code == 200
