from typing import Any

from rest_framework import serializers

from scans.models import Scan


class ScanSerializer(serializers.ModelSerializer[Scan]):
    class Meta:
        model = Scan
        fields = (
            "id",
            "label",
            "confidence",
            "model_version",
            "created_at",
            "confirmed",
            "corrected_label",
        )
        read_only_fields = fields


class FeedbackSerializer(serializers.Serializer[Any]):
    confirmed = serializers.BooleanField()
    corrected_label = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Reject a payload that is both confirmed-correct and carries a correction."""
        # A confirmed-correct scan can't also carry a correction (contradictory).
        if attrs.get("confirmed") and attrs.get("corrected_label"):
            raise serializers.ValidationError(
                "corrected_label must be empty when confirmed is true"
            )
        return attrs
