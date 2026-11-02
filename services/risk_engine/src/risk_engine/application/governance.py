"""Rule and model governance (SPEC 13.4): draft → backtest → submit → approve (maker ≠ checker),
rollback, challenger deployment and promotion, approvals inbox."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

import structlog
from pbip_common.auth import Principal, Role
from pbip_common.clock import Clock
from pbip_common.errors import Conflict, Forbidden, NotFound, ValidationFailed
from pbip_common.ids import uuid7

from risk_engine.domain.ports import GovernanceStore, ModelHolder, ModelProvider, RulesSource
from risk_engine.domain.rules import Rule, validate
from risk_engine.domain.scoring import band_for, combine, run_rules

log = structlog.get_logger(__name__)
ANALYSTS = (Role.FRAUD_ANALYST, Role.FRAUD_SUPERVISOR)
READERS = (Role.FRAUD_ANALYST, Role.FRAUD_SUPERVISOR, Role.COMPLIANCE_OFFICER, Role.SERVICE)
ALERT_BANDS = {"HOLD", "BLOCK"}
MIN_SHADOW_SCORES = 1000


class MakerCheckerViolation(Forbidden):
    code = "MAKER_CHECKER"
    title = "The approver must be a different person from the requester."


class BacktestRequired(Conflict):
    code = "BACKTEST_REQUIRED"
    title = "Run a backtest before submitting this rule."


def _rule(r: dict[str, Any]) -> Rule:
    return Rule(
        str(r["id"]),
        r["rule_key"],
        r["name"],
        r["condition"],
        r["score_weight"],
        r["is_hard_floor"],
        r["floor_band"],
        r["version"],
    )


def _public(r: dict[str, Any]) -> dict[str, Any]:
    out = {k: (str(v) if isinstance(v, UUID) else v) for k, v in r.items()}
    for k in ("activated_at", "created_at", "decided_at", "period_start", "period_end", "run_at"):
        value = out.get(k)
        if value is not None and not isinstance(value, str):
            out[k] = value.isoformat()
    if "rule_ids" in out:
        out["rule_ids"] = [str(x) for x in out["rule_ids"]]
    return out


class GovernanceService:
    def __init__(
        self,
        store: GovernanceStore,
        rules: RulesSource,
        clock: Clock,
        models: ModelProvider,
        holder: ModelHolder,
    ) -> None:
        self._store = store
        self._rules = rules
        self._clock = clock
        self._models = models
        self._holder = holder

    # ------------------------------------------------------------------ rules
    async def list_rules(self, p: Principal) -> dict[str, Any]:
        p.require(*READERS)
        async with self._store.unit() as tx:
            active = await tx.active_ruleset()
            return {
                "items": [_public(r) for r in await tx.rules()],
                "active_ruleset_version": active.get("version"),
            }

    async def rulesets(self, p: Principal) -> dict[str, Any]:
        p.require(*READERS)
        async with self._store.unit() as tx:
            return {"items": [_public(r) for r in await tx.rulesets()]}

    async def draft(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        p.require(*ANALYSTS)
        validate(body["condition"])
        floor = body.get("floor_band")
        if body.get("is_hard_floor") and floor not in ("STEP_UP", "HOLD", "BLOCK"):
            raise ValidationFailed("a hard-floor rule needs floor_band STEP_UP, HOLD or BLOCK")
        now = self._clock.now()
        async with self._store.unit() as tx:
            row = {
                "id": uuid7(),
                "rule_key": body["rule_key"],
                "version": await tx.next_rule_version(body["rule_key"]),
                "name": body["name"],
                "description": body.get("description", ""),
                "condition": body["condition"],
                "score_weight": body.get("score_weight", 0),
                "is_hard_floor": bool(body.get("is_hard_floor")),
                "floor_band": floor,
                "status": "DRAFT",
                "maker_id": p.subject,
                "created_at": now,
            }
            await tx.insert_rule(row)
            return _public(row)

    async def backtest(self, p: Principal, rule_id: UUID, days: int = 30) -> dict[str, Any]:
        """Replay stored feature snapshots with the candidate ruleset vs. the active one."""
        p.require(*ANALYSTS)
        now = self._clock.now()
        start = now - timedelta(days=days)
        async with self._store.unit() as tx:
            rule = await tx.rule(rule_id)
            if rule is None:
                raise NotFound("rule not found")
            active = await tx.active_ruleset()
            current = [_rule(r) for r in await tx.rules_by_ids(list(active["rule_ids"]))]
            candidate = [r for r in current if r.rule_key != rule["rule_key"]]
            if rule["status"] != "RETIRED":
                candidate.append(_rule(rule))
            snaps = await tx.snapshots(start, now)
            labels = await tx.labels([s["subject_id"] for s in snaps])
            counts = {
                "before": 0,
                "after": 0,
                "added_tp": 0,
                "added_fp": 0,
                "removed_tp": 0,
                "removed_fp": 0,
            }
            for s in snaps:
                before = self._alert(current, s)
                after = self._alert(candidate, s)
                fraud = labels.get(s["subject_id"], "GENUINE") != "GENUINE"
                counts["before"] += before
                counts["after"] += after
                if after and not before:
                    counts["added_tp" if fraud else "added_fp"] += 1
                elif before and not after:
                    counts["removed_tp" if fraud else "removed_fp"] += 1
            bt = {
                "id": uuid7(),
                "rule_id": rule_id,
                "period_start": start,
                "period_end": now,
                "alerts_before": counts["before"],
                "alerts_after": counts["after"],
                "added_tp": counts["added_tp"],
                "added_fp": counts["added_fp"],
                "removed_tp": counts["removed_tp"],
                "removed_fp": counts["removed_fp"],
                "details": {
                    "snapshots": len(snaps),
                    "labelled_fraud": sum(1 for v in labels.values() if v != "GENUINE"),
                    "active_ruleset_version": active["version"],
                },
                "created_at": now,
            }
            await tx.insert_backtest(bt)
            await tx.update_rule(rule_id, backtest_id=bt["id"])
            return _public(bt)

    @staticmethod
    def _alert(rules: list[Rule], snap: dict[str, Any]) -> bool:
        r = run_rules(rules, snap["features"])
        return band_for(combine(r.rule_score, r.floor_band, snap.get("ml_score"))) in ALERT_BANDS

    async def submit(self, p: Principal, rule_id: UUID) -> dict[str, Any]:
        p.require(*ANALYSTS)
        async with self._store.unit() as tx:
            rule = await tx.rule(rule_id, lock=True)
            if rule is None:
                raise NotFound("rule not found")
            if rule["status"] != "DRAFT":
                raise Conflict(f"rule is {rule['status']}")
            if rule["backtest_id"] is None:
                raise BacktestRequired()
            await tx.update_rule(rule_id, status="PENDING_APPROVAL")
            await self._request(
                tx,
                "RULE_ACTIVATE",
                str(rule_id),
                f"Activate {rule['rule_key']} v{rule['version']}: {rule['name']}",
                {"backtest_id": str(rule["backtest_id"])},
                rule["maker_id"],
            )
            rule["status"] = "PENDING_APPROVAL"
            return _public(rule)

    async def request_retire(self, p: Principal, rule_id: UUID) -> dict[str, Any]:
        p.require(*ANALYSTS)
        async with self._store.unit() as tx:
            rule = await tx.rule(rule_id)
            if rule is None or rule["status"] != "ACTIVE":
                raise NotFound("active rule not found")
            return await self._request(
                tx,
                "RULE_RETIRE",
                str(rule_id),
                f"Retire {rule['rule_key']} v{rule['version']}",
                {},
                p.subject,
            )

    async def request_rollback(self, p: Principal) -> dict[str, Any]:
        p.require(*ANALYSTS)
        async with self._store.unit() as tx:
            active = await tx.active_ruleset()
            if not active.get("previous_version"):
                raise Conflict("there is no previous ruleset to roll back to")
            return await self._request(
                tx,
                "RULESET_ROLLBACK",
                str(active["version"]),
                f"Roll back ruleset v{active['version']} to v{active['previous_version']}",
                {"to_version": active["previous_version"]},
                p.subject,
            )

    async def _request(
        self, tx: Any, kind: str, subject: str, summary: str, payload: dict[str, Any], maker: str
    ) -> dict[str, Any]:
        if await tx.pending_approval(kind, subject):
            raise Conflict("an approval request is already pending")
        row = {
            "id": uuid7(),
            "kind": kind,
            "subject_id": subject,
            "summary": summary[:300],
            "payload": payload,
            "maker_id": maker,
            "status": "PENDING",
            "created_at": self._clock.now(),
        }
        await tx.insert_approval(row)
        return _public(row)

    # -------------------------------------------------------------- approvals
    async def approvals(self, p: Principal, status: str | None = "PENDING") -> dict[str, Any]:
        p.require(Role.FRAUD_SUPERVISOR, Role.COMPLIANCE_OFFICER, Role.FRAUD_ANALYST)
        async with self._store.unit() as tx:
            return {"items": [_public(a) for a in await tx.approvals(status)]}

    async def decide(
        self, p: Principal, approval_id: UUID, approve: bool, reason: str | None = None
    ) -> dict[str, Any]:
        p.require(Role.FRAUD_SUPERVISOR)
        now = self._clock.now()
        async with self._store.unit() as tx:
            a = await tx.approval(approval_id, lock=True)
            if a is None:
                raise NotFound("approval not found")
            if a["status"] != "PENDING":
                raise Conflict(f"already {a['status']}")
            if a["maker_id"] == p.subject:
                raise MakerCheckerViolation()
            if approve:
                await self._apply(tx, a, p.subject, now)
            elif a["kind"] == "RULE_ACTIVATE":
                await tx.update_rule(UUID(a["subject_id"]), status="DRAFT")
            await tx.decide(
                approval_id, "APPROVED" if approve else "REJECTED", p.subject, reason, now
            )
            a.update(status="APPROVED" if approve else "REJECTED", checker_id=p.subject)
        self._rules.invalidate()
        if approve and a["kind"] == "MODEL_PROMOTE":
            await self.reload()
        log.info("approval_decided", kind=a["kind"], approved=approve)
        return _public(a)

    async def _apply(self, tx: Any, a: dict[str, Any], checker: str, now: Any) -> None:
        kind = a["kind"]
        if kind in ("RULE_ACTIVATE", "RULE_RETIRE"):
            rule = await tx.rule(UUID(a["subject_id"]), lock=True)
            active = await tx.active_ruleset(lock=True)
            current = await tx.rules_by_ids(list(active["rule_ids"]))
            keep = [r for r in current if r["rule_key"] != rule["rule_key"]]
            for r in current:
                if r["rule_key"] == rule["rule_key"]:
                    await tx.update_rule(r["id"], status="RETIRED")
            ids = [r["id"] for r in keep]
            if kind == "RULE_ACTIVATE":
                ids.append(rule["id"])
                await tx.update_rule(
                    rule["id"], status="ACTIVE", checker_id=checker, activated_at=now
                )
            version = await tx.max_ruleset_version() + 1
            await tx.activate_ruleset(version, ids, checker, active["version"], now, new=True)
        elif kind == "RULESET_ROLLBACK":
            target = await tx.ruleset(int(a["payload"]["to_version"]))
            if target is None:
                raise NotFound("ruleset not found")
            await tx.activate_ruleset(target["version"], [], checker, None, now, new=False)
            for r in await tx.rules_by_ids(list(target["rule_ids"])):
                await tx.update_rule(r["id"], status="ACTIVE")
        elif kind == "MODEL_PROMOTE":
            await tx.retire_role("CHAMPION")
            if a["payload"].get("was_challenger"):
                await tx.retire_role("CHALLENGER")  # the challenger becomes the champion
            await tx.insert_deployment(
                {
                    "id": uuid7(),
                    "model_name": "fraud-lgbm",
                    "model_version": a["subject_id"],
                    "role": "CHAMPION",
                    "status": "ACTIVE",
                    "requested_by": a["maker_id"],
                    "approved_by": checker,
                    "activated_at": now,
                    "metrics": a["payload"].get("report", {}),
                    "created_at": now,
                }
            )

    # ----------------------------------------------------------------- models
    async def reload(self) -> dict[str, Any]:
        """Load the active champion/challenger (every worker polls this; hot reload)."""
        async with self._store.unit() as tx:
            deps = await tx.deployments()
        champion = next((d for d in deps if d["role"] == "CHAMPION"), None)
        challenger = next((d for d in deps if d["role"] == "CHALLENGER"), None)
        if (
            champion and champion["model_version"],
            challenger and challenger["model_version"],
        ) == self._holder.versions():
            return {
                "champion": champion and champion["model_version"],
                "challenger": challenger and challenger["model_version"],
                "changed": False,
            }
        c = await self._models.load(champion["model_version"]) if champion else None
        s = await self._models.load(challenger["model_version"]) if challenger else None
        self._holder.set(c, s)
        log.info("models_reloaded", champion=c and c.version, challenger=s and s.version)
        return {"champion": c and c.version, "challenger": s and s.version, "changed": True}

    async def deploy_challenger(self, p: Principal, version: str) -> dict[str, Any]:
        """Shadow deployment never affects decisions, so it needs no approval."""
        p.require(Role.FRAUD_SUPERVISOR, Role.SERVICE)
        await self._models.load(version)  # fail fast if the version does not exist
        now = self._clock.now()
        async with self._store.unit() as tx:
            await tx.retire_role("CHALLENGER")
            await tx.insert_deployment(
                {
                    "id": uuid7(),
                    "model_name": "fraud-lgbm",
                    "model_version": version,
                    "role": "CHALLENGER",
                    "status": "ACTIVE",
                    "requested_by": p.subject,
                    "approved_by": None,
                    "activated_at": now,
                    "metrics": {},
                    "created_at": now,
                }
            )
        return await self.reload()

    async def bootstrap_champion(self, version: str, actor: str = "bootstrap") -> None:
        """First deployment of an environment (seed): no previous champion exists to protect."""
        await self._models.load(version)
        now = self._clock.now()
        async with self._store.unit() as tx:
            if any(d["role"] == "CHAMPION" for d in await tx.deployments()):
                return
            await tx.insert_deployment(
                {
                    "id": uuid7(),
                    "model_name": "fraud-lgbm",
                    "model_version": version,
                    "role": "CHAMPION",
                    "status": "ACTIVE",
                    "requested_by": actor,
                    "approved_by": actor,
                    "activated_at": now,
                    "metrics": {},
                    "created_at": now,
                }
            )

    async def report(self, p: Principal) -> dict[str, Any]:
        """Champion vs challenger on shadow traffic: PR-AUC on labelled rows, alert rates,
        latency."""
        p.require(*READERS)
        async with self._store.unit() as tx:
            deps = await tx.deployments(active_only=False)
            active = [d for d in deps if d["status"] == "ACTIVE"]
            challenger = next((d for d in active if d["role"] == "CHALLENGER"), None)
            rows = await tx.shadow_rows(challenger["model_version"]) if challenger else []
            labels = await tx.labels([r["subject_id"] for r in rows])
        report: dict[str, Any] = {
            "shadow_scores": len(rows),
            "min_shadow_scores_for_promotion": MIN_SHADOW_SCORES,
        }
        if rows:
            y = [labels.get(r["subject_id"], "GENUINE") != "GENUINE" for r in rows]
            champ = [r["ml_score"] or 0 for r in rows]
            chall = [r["shadow_score"] or 0 for r in rows]
            report.update(
                {
                    "labelled": len([r for r in rows if r["subject_id"] in labels]),
                    "champion_pr_auc": _pr_auc(champ, y),
                    "challenger_pr_auc": _pr_auc(chall, y),
                    "champion_alert_rate": sum(s >= 600 for s in champ) / len(rows),
                    "challenger_alert_rate": sum(s >= 600 for s in chall) / len(rows),
                    "latency_ms_p99": sorted(r["latency_ms"] for r in rows)[
                        int(0.99 * (len(rows) - 1))
                    ],
                }
            )
        return {
            "deployments": [_public(d) for d in deps[:20]],
            "report": report,
            "loaded": dict(zip(("champion", "challenger"), self._holder.versions(), strict=True)),
        }

    async def request_promotion(self, p: Principal, version: str) -> dict[str, Any]:
        p.require(*ANALYSTS)
        rep = (await self.report(p))["report"]
        async with self._store.unit() as tx:
            deps = await tx.deployments()
            champion = next((d for d in deps if d["role"] == "CHAMPION"), None)
            challenger = next((d for d in deps if d["role"] == "CHALLENGER"), None)
            if champion and (challenger is None or challenger["model_version"] != version):
                raise Conflict("deploy this version as challenger (shadow) first")
            if champion and rep["shadow_scores"] < MIN_SHADOW_SCORES:
                raise Conflict(
                    f"needs at least {MIN_SHADOW_SCORES} shadow scores (has {rep['shadow_scores']})"
                )
            return await self._request(
                tx,
                "MODEL_PROMOTE",
                version,
                f"Promote {version} to champion",
                {"report": rep, "was_challenger": challenger is not None},
                p.subject,
            )


def _pr_auc(scores: list[int], y: list[bool]) -> float | None:
    """Average precision without numpy (small, dependency-free)."""
    pos = sum(y)
    if pos == 0:
        return None
    ranked = sorted(zip(scores, y, strict=True), key=lambda t: -t[0])
    tp = 0
    ap = 0.0
    for i, (_, label) in enumerate(ranked, start=1):
        if label:
            tp += 1
            ap += tp / i
    return round(ap / pos, 4)
