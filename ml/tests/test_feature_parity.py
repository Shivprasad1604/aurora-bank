"""UC09-AC8: online (Redis) and offline (in-memory, training) features match on a replayed
sample of the synthetic history."""

from pathlib import Path

import fakeredis.aioredis
import pytest
from fraud.features import feature_rows
from pbip_features import InMemoryStore, RedisStore
from pbip_generator.core import GenConfig, Generator
from pbip_generator.io import to_frames, write_tables

KEY = b"parity-key"


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("small")
    write_tables(to_frames(Generator(GenConfig(customers=60, months=2, seed=11)).run()), out)
    return out


@pytest.mark.ac("UC09-AC8")
async def test_online_offline_feature_parity(dataset: Path) -> None:
    offline = await feature_rows(InMemoryStore(), dataset, KEY)
    online = await feature_rows(RedisStore(fakeredis.aioredis.FakeRedis()), dataset, KEY)
    assert len(offline) == len(online) > 200
    mismatches = [
        (a["transfer_id"], k, a[k], b[k])
        for a, b in zip(offline, online, strict=True)
        for k in a
        if a[k] != b[k]
    ]
    assert not mismatches, mismatches[:10]
    assert sum(r["label"] for r in offline) > 0  # the sample includes fraud


async def test_no_time_leakage(dataset: Path) -> None:
    rows = await feature_rows(InMemoryStore(), dataset, KEY)
    # The first transfer to a payee must be flagged as such — computed before it is recorded.
    seen: set[tuple[str, str]] = set()
    import polars as pl

    payee_of = {
        r["transfer_id"]: r["payee_id"]
        for r in pl.read_parquet(dataset / "transfers.parquet").iter_rows(named=True)
    }
    for r in rows:
        key = (r["customer_id"], payee_of[r["transfer_id"]])
        assert r["is_first_transfer_to_payee"] == (key not in seen)
        seen.add(key)
