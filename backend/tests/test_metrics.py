"""The backend Prometheus /metrics endpoint (NFR-8)."""

import pytest
from rest_framework.test import APIClient


@pytest.mark.django_db
def test_metrics_endpoint_counts_requests() -> None:
    client = APIClient()
    client.get("/health/")  # generate a request to count
    resp = client.get("/metrics/")
    assert resp.status_code == 200
    assert "text/plain" in resp["content-type"]
    body = resp.content.decode()
    assert "django_http_requests_total" in body
    assert "django_http_request_seconds" in body


@pytest.mark.django_db
def test_metrics_endpoint_is_public() -> None:
    # Scrapers hit it without auth; it must not require a JWT.
    assert APIClient().get("/metrics/").status_code == 200
