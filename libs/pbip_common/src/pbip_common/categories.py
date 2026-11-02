"""Transaction categoriser shared by payments_core (history filters) and intelligence.

Resolution order: merchant code → channel → fallback "Other". The packaged
`data/categories.yaml` is kept identical to the repository's `data/categories.yaml` (tested).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

import yaml

FALLBACK = "Other"


@dataclass(frozen=True, slots=True)
class Categoriser:
    by_merchant_code: dict[str, str]
    by_channel: dict[str, str]
    names: tuple[str, ...]
    fallback: str = FALLBACK

    def categorise(self, merchant_code: str | None, channel: str | None) -> str:
        if merchant_code and merchant_code in self.by_merchant_code:
            return self.by_merchant_code[merchant_code]
        if channel and channel in self.by_channel:
            return self.by_channel[channel]
        return self.fallback

    @classmethod
    def from_mapping(cls, doc: dict[str, Any]) -> Categoriser:
        by_mcc: dict[str, str] = {}
        by_channel: dict[str, str] = {}
        names: list[str] = []
        fallback = FALLBACK
        for cat in doc["categories"]:
            name = str(cat["name"])
            names.append(name)
            for code in cat.get("merchant_codes", []):
                by_mcc[str(code)] = name
            for ch in cat.get("channels", []):
                by_channel[str(ch)] = name
            if cat.get("fallback"):
                fallback = name
        return cls(by_mcc, by_channel, tuple(names), fallback)


def packaged_yaml() -> str:
    return (resources.files("pbip_common") / "data" / "categories.yaml").read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def default_categoriser() -> Categoriser:
    return Categoriser.from_mapping(yaml.safe_load(packaged_yaml()))
