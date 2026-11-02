"""Feature stores. `InMemoryStore` (offline training, fixtures, tests) and `RedisStore` (online)
implement the same update API with the same semantics; the parity test proves they agree."""

from __future__ import annotations

from typing import Any, Protocol

from pbip_features.compute import DAY, CustomerState, PayeeInfo

RETENTION_S = 91 * DAY
FAILED_LOGIN_RETENTION_S = 2 * DAY


class FeatureStore(Protocol):
    async def set_customer(
        self, cid: str, joined_at: float, usual_city: str | None, usual_hour: int
    ) -> None: ...

    async def record_balance(self, cid: str, account_id: str, available_minor: int) -> None: ...

    async def record_outgoing(
        self, cid: str, ts: float, amount_minor: int, payee_id: str | None, ref: str
    ) -> None: ...

    async def record_payee(
        self, payee_id: str, created_at: float, name_check: str, account_key: str
    ) -> None: ...

    async def record_login(
        self, cid: str, ts: float, device: str | None, city: str | None, success: bool
    ) -> None: ...

    async def record_password_change(self, cid: str, ts: float) -> None: ...

    async def add_reputation_report(self, account_key: str, n: int = 1) -> None: ...

    async def load(
        self, cid: str, account_id: str | None, payee_id: str | None, at: float
    ) -> CustomerState: ...


class InMemoryStore:
    def __init__(self) -> None:
        self.customers: dict[str, CustomerState] = {}
        self.balances: dict[tuple[str, str], int] = {}
        self.payees: dict[str, tuple[float, str, str]] = {}
        self.reputation: dict[str, int] = {}
        self._refs: set[str] = set()

    def _c(self, cid: str) -> CustomerState:
        return self.customers.setdefault(cid, CustomerState(joined_at=0.0))

    async def set_customer(
        self, cid: str, joined_at: float, usual_city: str | None, usual_hour: int
    ) -> None:
        c = self._c(cid)
        c.joined_at, c.usual_city, c.usual_hour = joined_at, usual_city, usual_hour

    async def record_balance(self, cid: str, account_id: str, available_minor: int) -> None:
        self.balances[(cid, account_id)] = available_minor

    async def record_outgoing(
        self, cid: str, ts: float, amount_minor: int, payee_id: str | None, ref: str
    ) -> None:
        if ref in self._refs:  # idempotent on the transfer reference
            return
        self._refs.add(ref)
        c = self._c(cid)
        c.outgoing.append((ts, amount_minor, payee_id))
        c.outgoing = [o for o in c.outgoing if o[0] >= ts - RETENTION_S]

    async def record_payee(
        self, payee_id: str, created_at: float, name_check: str, account_key: str
    ) -> None:
        self.payees[payee_id] = (created_at, name_check, account_key)

    async def record_login(
        self, cid: str, ts: float, device: str | None, city: str | None, success: bool
    ) -> None:
        c = self._c(cid)
        if not success:
            c.failed_logins = [x for x in c.failed_logins if x >= ts - FAILED_LOGIN_RETENTION_S]
            c.failed_logins.append(ts)
            return
        if device:
            c.devices[device] = min(c.devices.get(device, ts), ts)
            c.last_device = device
        if city:
            c.cities[city] = min(c.cities.get(city, ts), ts)
            c.last_city = city

    async def record_password_change(self, cid: str, ts: float) -> None:
        self._c(cid).password_changed_at = ts

    async def add_reputation_report(self, account_key: str, n: int = 1) -> None:
        self.reputation[account_key] = self.reputation.get(account_key, 0) + n

    async def load(
        self, cid: str, account_id: str | None, payee_id: str | None, at: float
    ) -> CustomerState:
        src = self._c(cid)
        payee = None
        if payee_id and payee_id in self.payees:
            created, check, key = self.payees[payee_id]
            payee = PayeeInfo(created, check, self.reputation.get(key, 0))
        return CustomerState(
            joined_at=src.joined_at,
            usual_city=src.usual_city,
            usual_hour=src.usual_hour,
            devices=dict(src.devices),
            cities=dict(src.cities),
            outgoing=[o for o in src.outgoing if at - RETENTION_S <= o[0] < at],
            balance_minor=self.balances.get((cid, account_id), 0) if account_id else 0,
            failed_logins=[x for x in src.failed_logins if x <= at],
            password_changed_at=src.password_changed_at,
            last_device=src.last_device,
            last_city=src.last_city,
            payee=payee,
        )


class RedisStore:
    """Online store. One pipelined round trip per load (SPEC 13.1 budget: 20 ms)."""

    def __init__(self, redis: Any, prefix: str = "rf") -> None:
        self.r = redis
        self.p = prefix

    def _k(self, cid: str, part: str) -> str:
        return f"{self.p}:{cid}:{part}"

    async def set_customer(
        self, cid: str, joined_at: float, usual_city: str | None, usual_hour: int
    ) -> None:
        mapping: dict[str, Any] = {"joined_at": joined_at, "usual_hour": usual_hour}
        if usual_city:
            mapping["usual_city"] = usual_city
        await self.r.hset(self._k(cid, "meta"), mapping=mapping)

    async def record_balance(self, cid: str, account_id: str, available_minor: int) -> None:
        await self.r.hset(self._k(cid, "bal"), account_id, available_minor)

    async def record_outgoing(
        self, cid: str, ts: float, amount_minor: int, payee_id: str | None, ref: str
    ) -> None:
        key = self._k(cid, "out")
        pipe = self.r.pipeline()
        pipe.zadd(key, {f"{ref}|{amount_minor}|{payee_id or ''}": ts}, nx=True)
        pipe.zremrangebyscore(key, "-inf", ts - RETENTION_S)
        pipe.expire(key, int(RETENTION_S))
        await pipe.execute()

    async def record_payee(
        self, payee_id: str, created_at: float, name_check: str, account_key: str
    ) -> None:
        await self.r.hset(
            f"{self.p}:payee:{payee_id}",
            mapping={
                "created_at": created_at,
                "name_check": name_check,
                "account_key": account_key,
            },
        )

    async def record_login(
        self, cid: str, ts: float, device: str | None, city: str | None, success: bool
    ) -> None:
        pipe = self.r.pipeline()
        if not success:
            key = self._k(cid, "fail")
            pipe.zadd(key, {f"{ts}": ts})
            pipe.zremrangebyscore(key, "-inf", ts - FAILED_LOGIN_RETENTION_S)
            await pipe.execute()
            return
        # First-seen semantics: keep the earliest timestamp (HSETNX + min via Lua-free path).
        if device:
            pipe.hsetnx(self._k(cid, "dev"), device, ts)
            pipe.hset(self._k(cid, "meta"), "last_device", device)
        if city:
            pipe.hsetnx(self._k(cid, "city"), city, ts)
            pipe.hset(self._k(cid, "meta"), "last_city", city)
        await pipe.execute()
        for part, value in (("dev", device), ("city", city)):
            if value:
                first = float(await self.r.hget(self._k(cid, part), value))
                if ts < first:  # out-of-order replay: keep the earliest sighting
                    await self.r.hset(self._k(cid, part), value, ts)

    async def record_password_change(self, cid: str, ts: float) -> None:
        await self.r.hset(self._k(cid, "meta"), "password_changed_at", ts)

    async def add_reputation_report(self, account_key: str, n: int = 1) -> None:
        await self.r.incrby(f"{self.p}:rep:{account_key}", n)

    async def load(
        self, cid: str, account_id: str | None, payee_id: str | None, at: float
    ) -> CustomerState:
        pipe = self.r.pipeline()
        pipe.hgetall(self._k(cid, "meta"))
        pipe.hgetall(self._k(cid, "dev"))
        pipe.hgetall(self._k(cid, "city"))
        pipe.zrangebyscore(self._k(cid, "out"), at - RETENTION_S, f"({at}", withscores=True)
        pipe.zrangebyscore(self._k(cid, "fail"), "-inf", at)
        pipe.hget(self._k(cid, "bal"), account_id or "-")
        pipe.hgetall(f"{self.p}:payee:{payee_id}" if payee_id else f"{self.p}:payee:-")
        meta, dev, city, out, fail, bal, payee_raw = await pipe.execute()
        meta = _decode(meta)
        payee = None
        if payee_raw:
            pr = _decode(payee_raw)
            reports = await self.r.get(f"{self.p}:rep:{pr['account_key']}")
            payee = PayeeInfo(float(pr["created_at"]), pr["name_check"], int(reports or 0))
        outgoing: list[tuple[float, int, str | None]] = []
        for member, score in out:
            m = member.decode() if isinstance(member, bytes) else member
            _, amount, payee_id_s = m.split("|")
            outgoing.append((float(score), int(amount), payee_id_s or None))
        return CustomerState(
            joined_at=float(meta.get("joined_at", 0)),
            usual_city=meta.get("usual_city"),
            usual_hour=int(meta.get("usual_hour", 14)),
            devices={k: float(v) for k, v in _decode(dev).items()},
            cities={k: float(v) for k, v in _decode(city).items()},
            outgoing=outgoing,
            balance_minor=int(bal or 0),
            failed_logins=[float(x) for x in fail],
            password_changed_at=float(meta["password_changed_at"])
            if "password_changed_at" in meta
            else None,
            last_device=meta.get("last_device"),
            last_city=meta.get("last_city"),
            payee=payee,
        )


def _decode(d: dict[Any, Any]) -> dict[str, str]:
    return {
        (k.decode() if isinstance(k, bytes) else k): (
            v.decode() if isinstance(v, bytes) else str(v)
        )
        for k, v in d.items()
    }
