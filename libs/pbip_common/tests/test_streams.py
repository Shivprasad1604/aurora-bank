from datetime import UTC, datetime

import fakeredis.aioredis
import pytest
from pbip_common.events import EventEnvelope
from pbip_common.streams import StreamConsumer


class Recorder(StreamConsumer):
    def __init__(self, redis: object, fail_times: int = 0) -> None:
        super().__init__(redis, "s.test", "g1", "c1")
        self.seen: list[str] = []
        self.fail_times = fail_times
        self.calls = 0

    async def handle(self, envelope: EventEnvelope) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("boom")
        self.seen.append(envelope.event_type)


def _env(t: str = "Ping") -> EventEnvelope:
    return EventEnvelope(event_type=t, occurred_at=datetime(2026, 1, 1, tzinfo=UTC), producer="t")


@pytest.fixture
def redis() -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis()


async def test_consume_and_ack(redis: fakeredis.aioredis.FakeRedis) -> None:
    c = Recorder(redis)
    await c.ensure_group()
    await c.ensure_group()  # idempotent
    await redis.xadd("s.test", _env("A").to_stream_fields())
    assert await c.poll_once(block_ms=10) == 1
    assert c.seen == ["A"]
    pending = await redis.xpending("s.test", "g1")
    assert pending["pending"] == 0


async def test_retry_then_success(redis: fakeredis.aioredis.FakeRedis) -> None:
    c = Recorder(redis, fail_times=2)
    await c.ensure_group()
    await redis.xadd("s.test", _env().to_stream_fields())
    await c.poll_once(block_ms=10)
    assert c.seen == []
    await c.reclaim_once(min_idle_ms=0)
    await c.reclaim_once(min_idle_ms=0)
    assert c.seen == ["Ping"]
    assert await redis.xlen("s.test.dlq") == 0


async def test_dlq_after_five_failures(redis: fakeredis.aioredis.FakeRedis) -> None:
    c = Recorder(redis, fail_times=100)
    await c.ensure_group()
    await redis.xadd("s.test", _env().to_stream_fields())
    await c.poll_once(block_ms=10)
    for _ in range(4):
        await c.reclaim_once(min_idle_ms=0)
    assert c.calls == 5
    assert await redis.xlen("s.test.dlq") == 1
    assert (await redis.xpending("s.test", "g1"))["pending"] == 0
    # nothing left to retry
    await c.reclaim_once(min_idle_ms=0)
    assert c.calls == 5


async def test_poison_message_goes_to_dlq(redis: fakeredis.aioredis.FakeRedis) -> None:
    c = Recorder(redis)
    await c.ensure_group()
    await redis.xadd("s.test", {"junk": "x"})
    await c.poll_once(block_ms=10)
    for _ in range(4):
        await c.reclaim_once(min_idle_ms=0)
    assert await redis.xlen("s.test.dlq") == 1
