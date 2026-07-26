"""The export_feedback management command (FR-16, consent-gated)."""

import json
from io import StringIO

import pytest
from accounts.models import User
from django.core.management import call_command
from scans.models import Scan


def _scan(user: User, label: str, *, confirmed: bool | None, corrected: str = "") -> None:
    Scan.objects.create(
        user=user,
        label=label,
        confidence=0.8,
        model_version="baseline_v1",
        confirmed=confirmed,
        corrected_label=corrected,
    )


@pytest.mark.django_db
def test_export_only_includes_consented_users() -> None:
    yes = User.objects.create_user(email="yes@x.com", password="pw", data_consent=True)
    no = User.objects.create_user(email="no@x.com", password="pw", data_consent=False)

    _scan(yes, "samosa", confirmed=True)  # confirmation
    _scan(yes, "idli", confirmed=False, corrected="dosa")  # correction
    _scan(no, "pizza", confirmed=False, corrected="burger")  # excluded (no consent)

    out = StringIO()
    call_command("export_feedback", stdout=out)
    report = json.loads(out.getvalue())

    assert report["consented_users"] == 1
    assert report["total_feedback"] == 2
    assert report["confirmed"] == {"samosa": 1}
    assert report["corrections"] == [{"from": "idli", "to": "dosa", "count": 1}]
    assert report["correction_total"] == 1


@pytest.mark.django_db
def test_export_ignores_unanswered_scans() -> None:
    user = User.objects.create_user(email="u@x.com", password="pw", data_consent=True)
    _scan(user, "samosa", confirmed=None)  # no feedback yet

    out = StringIO()
    call_command("export_feedback", stdout=out)
    report = json.loads(out.getvalue())
    assert report["total_feedback"] == 0


@pytest.mark.django_db
def test_export_skips_malformed_feedback() -> None:
    user = User.objects.create_user(email="u@x.com", password="pw", data_consent=True)
    _scan(user, "samosa", confirmed=False, corrected="")  # wrong, but no true label
    _scan(user, "idli", confirmed=True, corrected="dosa")  # contradictory

    out = StringIO()
    call_command("export_feedback", stdout=out)
    report = json.loads(out.getvalue())
    assert report["total_feedback"] == 2
    assert report["skipped"] == 2
    assert report["confirmed"] == {}
    assert report["corrections"] == []
