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
        """Register the optional --out path (stdout when omitted)."""
        parser.add_argument("--out", type=Path, default=None)

    def handle(self, *args: Any, **options: Any) -> None:
        """Aggregate consented feedback into the JSON manifest, skipping malformed rows."""
        consented = User.objects.filter(data_consent=True)
        scans = Scan.objects.filter(user__in=consented, confirmed__isnull=False)

        confirmed: Counter[str] = Counter()
        corrections: Counter[tuple[str, str]] = Counter()
        total = 0
        skipped = 0  # "wrong but no label given", or contradictory confirmed+corrected rows
        for scan in scans.iterator():
            total += 1
            if scan.confirmed:
                # A confirmed-correct scan must not also carry a correction.
                if scan.corrected_label:
                    skipped += 1
                else:
                    confirmed[scan.label] += 1
            elif scan.corrected_label:
                corrections[(scan.label, scan.corrected_label)] += 1
            else:
                skipped += 1  # marked wrong without a true label -> not usable for training

        report: dict[str, Any] = {
            "generated_at": timezone.now().isoformat(),
            "consented_users": consented.count(),
            "total_feedback": total,
            "confirmed": dict(confirmed),
            "corrections": [
                {"from": frm, "to": to, "count": n} for (frm, to), n in corrections.most_common()
            ],
            "correction_total": sum(corrections.values()),
            "skipped": skipped,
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
