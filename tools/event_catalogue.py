"""Generate docs/architecture/event-catalogue.md from contracts/events/*.json.

`uv run python tools/event_catalogue.py` rewrites the file; tests/unit/test_event_contracts.py
fails when it is stale or when code emits an event type without a contract.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts/events"
OUT = ROOT / "docs/architecture/event-catalogue.md"
SKIP = {"money", "login"}  # shared fragments, not events


def events() -> dict[str, tuple[str, dict[str, Any]]]:
    """event type → (contract file, schema)."""
    out: dict[str, tuple[str, dict[str, Any]]] = {}
    for path in sorted(CONTRACTS.glob("*.json")):
        if path.name == "envelope.json":
            continue
        for name, schema in json.loads(path.read_text("utf-8")).get("$defs", {}).items():
            if name not in SKIP:
                out[name] = (path.name, schema)
    return out


def _type(prop: dict[str, Any]) -> str:
    if "enum" in prop:
        return " \\| ".join(f"`{v}`" for v in prop["enum"])
    if "$ref" in prop:
        return "Money" if prop["$ref"].endswith("money") else prop["$ref"].split("/")[-1]
    t = prop.get("type", "object")
    t = " \\| ".join(t) if isinstance(t, list) else t
    return f"{t} ({prop['format']})" if "format" in prop else str(t)


def _stream_and_purpose(desc: str) -> tuple[str, str]:
    """Descriptions read "stream <name> — <purpose>" (older ones: "Stream <name> (...). ...")."""
    m = re.search(r"[Ss]tream\s+`?([a-z_.]+[a-z])`?", desc)
    if not m:
        return "—", desc
    rest = desc.partition(" — ")[2] or desc[m.end() :].strip(" .;:—-")
    return f"`{m.group(1)}`", rest


def render() -> str:
    lines = [
        "# Event catalogue",
        "",
        "Generated from `contracts/events/*.json` by `tools/event_catalogue.py`; "
        "do not edit by hand.",
        "",
        "**How events flow:**",
        "- Every event is written to its service's transactional **outbox** in the same database "
        "transaction as the state change.",
        "- A relay publishes it to a Redis Stream wrapped in the envelope "
        "(`contracts/events/envelope.json`): event id (UUIDv7), type, schema version, UTC time, "
        "producer, trace id and subject.",
        "- Consumers are idempotent (`processed_events`), `XACK` after success, and move a message "
        "to a DLQ after 5 failures.",
        "",
        "| Event | Stream | Contract | Purpose |",
        "|---|---|---|---|",
    ]
    evs = events()
    for name, (file, schema) in sorted(evs.items(), key=lambda kv: kv[0]):
        stream, purpose = _stream_and_purpose(schema.get("description", ""))
        lines.append(f"| [{name}](#{name.lower()}) | {stream} | `{file}` | {purpose} |")
    for name, (_file, schema) in sorted(evs.items(), key=lambda kv: kv[0]):
        lines += ["", f"## {name}", "", schema.get("description", ""), ""]
        props = schema.get("properties", {})
        if not props:
            continue
        required = set(schema.get("required", []))
        lines += ["| Field | Type | Required |", "|---|---|---|"]
        for field, prop in props.items():
            lines.append(f"| `{field}` | {_type(prop)} | {'yes' if field in required else ''} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    text = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text("utf-8") != text:
            sys.stderr.write("event-catalogue.md is stale: run tools/event_catalogue.py\n")
            sys.exit(1)
        return
    OUT.write_text(text, "utf-8", newline="\n")
    sys.stdout.write(f"wrote {OUT.relative_to(ROOT)} ({len(events())} events)\n")


if __name__ == "__main__":
    main()
