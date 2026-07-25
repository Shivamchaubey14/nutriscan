"""Export consent-gated feedback corrections as candidate training data (FR-16).

The retraining loop (ML-9) starts here: pull every scan the user gave feedback on
(confirmed correct, or corrected to another label), but ONLY for users who opted
in to contributing data (accounts.User.data_consent, NFR-5). Emits a JSON manifest
the pipeline uses to build dataset vNext:

  {
    "generated_at": "...", "consented_users": N, "total_feedback": N,
    "confirmed": {label: count},                 # labels the model got right
    "corrections": [{"from": label, "to": label, "count": N}],  # what to relabel
    "correction_total": N
  }

    python manage.py export_feedback --out ml/feedback/corrections.json
"""

import json
from collections import Counter
from pathlib import Path
from typing import Any

from accounts.models import User
from django.core.management.base import BaseCommand, CommandParser
from django.utils import timezone

from scans.models import Scan


class Command(BaseCommand):
    help = "Export consent-gated feedback corrections as candidate training data."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--out", type=Path, default=None)

    def handle(self, *args: Any, **options: Any) -> None:
        consented = User.objects.filter(data_consent=True)
        scans = Scan.objects.filter(user__in=consented, confirmed__isnull=False)

        confirmed: Counter[str] = Counter()
        corrections: Counter[tuple[str, str]] = Counter()
        for scan in scans.iterator():
            if scan.confirmed and not scan.corrected_label:
                confirmed[scan.label] += 1
            elif scan.corrected_label:
                corrections[(scan.label, scan.corrected_label)] += 1

        report: dict[str, Any] = {
            "generated_at": timezone.now().isoformat(),
            "consented_users": consented.count(),
            "total_feedback": scans.count(),
            "confirmed": dict(confirmed),
            "corrections": [
                {"from": frm, "to": to, "count": n} for (frm, to), n in corrections.most_common()
            ],
            "correction_total": sum(corrections.values()),
        }

        payload = json.dumps(report, indent=2)
        out: Path | None = options["out"]
        if out:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(payload + "\n", encoding="utf-8")
            self.stdout.write(
                f"wrote {out}: {report['correction_total']} corrections, "
                f"{sum(confirmed.values())} confirmations from {report['consented_users']} users"
            )
        else:
            self.stdout.write(payload)
