"""Offline feature rows for training: replay history in time order and, for each payee transfer,
compute features from the state *before* it (no leakage), then apply it to the state.

Uses the same `compute_features` and the same store update API as the online scorer, so
online and offline values match (UC09-AC8 parity test).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import polars as pl
from pbip_common.crypto import hmac_hex
from pbip_features import FeatureStore, TransferContext, compute_features

LABEL_FRAUD = {"FRAUD_ATO", "SCAM_APP"}


async def feature_rows(
    store: FeatureStore,
    data: Path,
    hmac_key: bytes,
    *,
    keep: Callable[[dict[str, Any]], bool] | None = None,
) -> list[dict[str, Any]]:
    customers = pl.read_parquet(data / "customers.parquet")
    for c in customers.iter_rows(named=True):
        await store.set_customer(
            c["customer_id"], c["joined_at"].timestamp(), c["city"], int(c["usual_login_hour"])
        )
        await store.record_login(
            c["customer_id"], c["joined_at"].timestamp(), c["primary_device"], c["city"], True
        )
    payees = {
        p["payee_id"]: p for p in pl.read_parquet(data / "payees.parquet").iter_rows(named=True)
    }
    keys = {
        pid: f"{hmac_hex(hmac_key, 'acct:' + p['account_number'])}:{p['bank_code']}"
        for pid, p in payees.items()
    }
    for pid, p in payees.items():
        await store.record_payee(
            pid, p["created_at"].timestamp(), p["name_check_result"], keys[pid]
        )
    labels = (
        {
            r["entity_id"]: r
            for r in pl.read_parquet(data / "fraud_labels.parquet").iter_rows(named=True)
        }
        if (data / "fraud_labels.parquet").exists()
        else {}
    )
    tx = pl.read_parquet(data / "transactions.parquet")
    events: list[tuple[float, int, str, dict[str, Any]]] = []
    for r in pl.read_parquet(data / "logins.parquet").iter_rows(named=True):
        events.append((r["occurred_at"].timestamp(), 0, "login", r))
    for r in pl.read_parquet(data / "password_changes.parquet").iter_rows(named=True):
        events.append((r["occurred_at"].timestamp(), 1, "password", r))
    for r in tx.iter_rows(named=True):
        events.append((r["occurred_at"].timestamp(), 2, "balance", r))
    for r in pl.read_parquet(data / "transfers.parquet").iter_rows(named=True):
        # Score just before the transfer's own ledger rows are applied.
        events.append((r["occurred_at"].timestamp(), 1, "transfer", r))
    events.sort(key=lambda e: (e[0], e[1]))
    victims: dict[str, set[str]] = {}
    rows: list[dict[str, Any]] = []
    for ts, _, kind, r in events:
        if kind == "login":
            await store.record_login(r["customer_id"], ts, r["device_id"], r["city"], r["success"])
        elif kind == "password":
            await store.record_password_change(r["customer_id"], ts)
        elif kind == "balance":
            await store.record_balance(r["customer_id"], r["account_id"], r["balance_after_minor"])
        else:
            if r["payee_id"] and (keep is None or keep(r)):
                state = await store.load(
                    r["customer_id"], r["source_account_id"], r["payee_id"], ts
                )
                f = compute_features(
                    state,
                    TransferContext(
                        at=ts,
                        amount_minor=r["amount_minor"],
                        transfer_type=r["type"],
                        payee_id=r["payee_id"],
                        device_id=r["device_id"],
                        city=r["city"],
                        questionnaire_flag=r["questionnaire_flag"],
                    ),
                )
                label = labels.get(r["transfer_id"])
                rows.append(
                    {
                        **f,
                        "transfer_id": r["transfer_id"],
                        "customer_id": r["customer_id"],
                        "occurred_at": ts,
                        "label": int(bool(label)),
                        "fraud_label": label["label"] if label else "GENUINE",
                        "scenario": r["scenario"],
                    }
                )
            await store.record_outgoing(
                r["customer_id"], ts, r["amount_minor"], r["payee_id"], r["transfer_id"]
            )
            # A confirmed fraud makes the receiving account "reported" for later transfers.
            if r["transfer_id"] in labels and r["payee_id"] in keys:
                who = victims.setdefault(keys[r["payee_id"]], set())
                if r["customer_id"] not in who:
                    who.add(r["customer_id"])
                    await store.add_reputation_report(keys[r["payee_id"]])
    return rows
