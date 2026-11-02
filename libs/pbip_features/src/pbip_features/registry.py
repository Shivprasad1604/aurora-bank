"""The single list of scoring-time features. Rules are validated against it."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class FeatureKind(StrEnum):
    NUMBER = "number"
    BOOL = "bool"
    CATEGORY = "category"


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    name: str
    kind: FeatureKind
    description: str
    categories: tuple[str, ...] = ()


FEATURES: dict[str, FeatureSpec] = {
    f.name: f
    for f in [
        FeatureSpec("amount_minor", FeatureKind.NUMBER, "Transfer amount in paise"),
        FeatureSpec(
            "txn_count_10m", FeatureKind.NUMBER, "Outgoing transfers in the last 10 minutes"
        ),
        FeatureSpec("txn_count_1h", FeatureKind.NUMBER, "Outgoing transfers in the last hour"),
        FeatureSpec("txn_count_24h", FeatureKind.NUMBER, "Outgoing transfers in the last 24 hours"),
        FeatureSpec("out_sum_24h_minor", FeatureKind.NUMBER, "Outgoing value in the last 24 hours"),
        FeatureSpec(
            "amount_to_p95_90d_ratio", FeatureKind.NUMBER, "Amount / 90-day p95 outgoing amount"
        ),
        FeatureSpec("amount_to_balance_ratio", FeatureKind.NUMBER, "Amount / available balance"),
        FeatureSpec(
            "balance_drain_ratio_60m",
            FeatureKind.NUMBER,
            "Share of balance sent out in 60 min incl. this",
        ),
        FeatureSpec("payee_age_hours", FeatureKind.NUMBER, "Hours since the payee was added"),
        FeatureSpec(
            "is_first_transfer_to_payee", FeatureKind.BOOL, "No previous transfer to this payee"
        ),
        FeatureSpec(
            "payee_name_check_result",
            FeatureKind.CATEGORY,
            "Name check outcome",
            ("MATCH", "CLOSE_MATCH", "NO_MATCH", "NONE"),
        ),
        FeatureSpec(
            "payee_reputation_reports",
            FeatureKind.NUMBER,
            "Confirmed fraud reports on payee account",
        ),
        FeatureSpec("new_device_24h", FeatureKind.BOOL, "Device first seen within 24 hours"),
        FeatureSpec("new_city_24h", FeatureKind.BOOL, "City first seen within 24 hours"),
        FeatureSpec(
            "geo_distance_km_from_usual", FeatureKind.NUMBER, "Distance from the usual city"
        ),
        FeatureSpec(
            "failed_logins_30m", FeatureKind.NUMBER, "Failed logins in the last 30 minutes"
        ),
        FeatureSpec(
            "hours_since_password_change",
            FeatureKind.NUMBER,
            "Hours since password change (9999 = never)",
        ),
        FeatureSpec(
            "hour_of_day_deviation",
            FeatureKind.NUMBER,
            "Circular distance in hours from usual activity hour",
        ),
        FeatureSpec("is_night", FeatureKind.BOOL, "Between 00:00 and 05:00 IST"),
        FeatureSpec("customer_tenure_days", FeatureKind.NUMBER, "Days since the customer joined"),
        FeatureSpec(
            "transfer_type", FeatureKind.CATEGORY, "Transfer type", ("OWN", "INTERNAL", "EXTERNAL")
        ),
        FeatureSpec("questionnaire_flag", FeatureKind.BOOL, "Scam questionnaire answered yes"),
    ]
}


def feature_names() -> list[str]:
    return list(FEATURES)
