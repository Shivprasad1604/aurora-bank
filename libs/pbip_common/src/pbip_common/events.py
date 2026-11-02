"""Event envelope shared by every producer and consumer (SPEC 7.5)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from pbip_common.ids import uuid7


class Subject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str | None = None
    subject_id: str | None = None


class EventEnvelope(BaseModel):
    """The standard event envelope (SPEC 7.5) wrapped around every stream message."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID = Field(default_factory=uuid7)
    event_type: str
    schema_version: int = 1
    occurred_at: datetime
    producer: str
    trace_id: str | None = None
    subject: Subject = Field(default_factory=Subject)
    payload: dict[str, Any] = Field(default_factory=dict)

    def to_stream_fields(self) -> dict[str, str]:
        """Serialise for XADD: one `envelope` field holding canonical JSON."""
        return {"envelope": self.model_dump_json()}

    @classmethod
    def from_stream_fields(cls, fields: dict[bytes | str, bytes | str]) -> EventEnvelope:
        raw = fields.get("envelope") or fields.get(b"envelope")
        if raw is None:
            raise ValueError("stream message has no envelope field")
        text = raw.decode() if isinstance(raw, bytes) else raw
        return cls.model_validate(json.loads(text))


# Stream names (SPEC 7.5 table).
class Streams:
    TRANSFERS = "payments.transfers"
    LEDGER = "payments.ledger"
    PAYEES = "payments.payees"
    LOGINS = "identity.logins"
    ASSESSMENTS = "risk.assessments"
    ALERTS = "fraud.alerts"
    CASES = "fraud.cases"
    CONSENTS = "customer.consents"
    RECOMMENDATIONS = "intel.recommendations"
    AUDIT = "audit.events"
    COMMANDS = "payments.commands"  # internal command stream (external payment send)
