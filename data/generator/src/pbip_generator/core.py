"""Synthetic dataset generation (SPEC 19).

Pipeline: customers → accounts → payees → planned intents (income, spends, transfers,
logins) → fraud injection → global time-ordered replay that enforces non-negative
balances → derived tables (clickstream, products, risk profiles, adoption labels).
Every random draw comes from a seeded `numpy.random.Generator`, so a seed fully determines
the dataset.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np

from pbip_generator import config as C  # noqa: N812
from pbip_generator.fraud import inject_fraud
from pbip_generator.model import Account, Customer, Intent, Payee, det_uuid7

IST_OFFSET = timedelta(hours=5, minutes=30)
SECOND_ACCOUNT_SHARE = {"high_earner": 1.0, "young_pro": 0.3, "retiree": 0.4}


@dataclass(frozen=True)
class GenConfig:
    customers: int = 1000
    months: int = 6
    seed: int = 42

    @classmethod
    def small(cls, seed: int = 42) -> GenConfig:
        return cls(customers=150, months=2, seed=seed)


def ist(d: date, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """Build a UTC datetime from an IST wall-clock time."""
    return datetime(d.year, d.month, d.day, hour, minute, second, tzinfo=UTC) - IST_OFFSET


def month_starts(months: int) -> list[date]:
    end = C.DATA_END + IST_OFFSET
    y, m = end.year, end.month
    out: list[date] = []
    for i in range(months - 1, -1, -1):
        mm = m - i
        yy = y
        while mm <= 0:
            mm += 12
            yy -= 1
        out.append(date(yy, mm, 1))
    return out


def days_in_month(d: date) -> int:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return (nxt - d).days


def income_band(monthly_rupees: int) -> str:
    for limit, band in [
        (25_000, "<25K"),
        (50_000, "25K-50K"),
        (1_00_000, "50K-1L"),
        (2_50_000, "1L-2.5L"),
    ]:
        if monthly_rupees < limit:
            return band
    return ">2.5L"


def age_band(age: int) -> str:
    for limit, band in [(25, "18-24"), (35, "25-34"), (45, "35-44"), (60, "45-59")]:
        if age < limit:
            return band
    return "60+"


def fee_for_external(amount_minor: int) -> tuple[int, int]:
    """External transfer fee and 18% GST (HALF_EVEN), per SPEC UC-04 and kickoff decision 3."""
    from decimal import ROUND_HALF_EVEN, Decimal

    fee = 250 if amount_minor < 10_000_00 else 500
    tax = int((Decimal(fee) * Decimal("0.18")).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
    return fee, tax


class Generator:
    def __init__(self, cfg: GenConfig) -> None:
        self.cfg = cfg
        self.rng = np.random.default_rng(cfg.seed)
        self.months = month_starts(cfg.months)
        self.start = ist(self.months[0], 0)
        self.end = C.DATA_END
        self.customers: list[Customer] = []
        self.accounts: dict[str, Account] = {}
        self.payees: dict[str, Payee] = {}
        self.external_accounts: dict[tuple[str, str], dict[str, Any]] = {}
        self.intents: list[Intent] = []
        self._seq = 0
        self._usernames: set[str] = set()
        self._acct_numbers: set[str] = set()
        self.mules: list[tuple[str, str, str]] = []  # (bank_code, account_number, holder)

    # ---------------------------------------------------------------- helpers
    def uid(self, ts: datetime) -> str:
        return det_uuid7(self.rng, ts)

    def seq(self) -> int:
        self._seq += 1
        return self._seq

    def add_intent(self, ts: datetime, kind: str, customer_id: str, **data: Any) -> Intent:
        it = Intent(ts, self.seq(), kind, customer_id, data)
        self.intents.append(it)
        return it

    def rand_amount(self, lo: int, hi: int) -> int:
        """Log-uniform rupee amount → paise, rounded to whole rupees (realistic receipts)."""
        v = math.exp(self.rng.uniform(math.log(lo), math.log(hi)))
        return round(v) * 100

    def account_number(self, prefix: str) -> str:
        while True:
            n = prefix + "".join(str(d) for d in self.rng.integers(0, 10, 12 - len(prefix)))
            if n not in self._acct_numbers:
                self._acct_numbers.add(n)
                return n

    def rand_time(self, d: date, hours: tuple[int, int]) -> datetime:
        h = int(self.rng.integers(hours[0], hours[1]))
        d, h = d + timedelta(days=h // 24), h % 24  # late-night hours roll into the next day
        return ist(d, h, int(self.rng.integers(0, 60)), int(self.rng.integers(0, 60)))

    # ---------------------------------------------------------------- customers
    def build_customers(self) -> None:
        codes = list(C.PERSONAS)
        weights = np.array([C.PERSONAS[c].weight for c in codes])
        weights = weights / weights.sum()
        for i in range(self.cfg.customers):
            if i < len(C.DEMO_CUSTOMERS):
                username, first, last, persona = C.DEMO_CUSTOMERS[i]
            else:
                persona = codes[int(self.rng.choice(len(codes), p=weights))]
                first = C.FIRST_NAMES[int(self.rng.integers(len(C.FIRST_NAMES)))]
                last = C.LAST_NAMES[int(self.rng.integers(len(C.LAST_NAMES)))]
                base = f"{first}.{last}".lower().replace("'", "")
                username, k = base, 1
                while username in self._usernames:
                    k += 1
                    username = f"{base}{k}"
            self._usernames.add(username)
            p = C.PERSONAS[persona]
            age = int(self.rng.integers(p.age[0], p.age[1] + 1))
            end_d = (self.end + IST_OFFSET).date()
            dob = date(
                end_d.year - age, int(self.rng.integers(1, 13)), int(self.rng.integers(1, 29))
            )
            tier = int(self.rng.choice(p.city_tiers))
            city, lat, lon = C.CITIES[tier][int(self.rng.integers(len(C.CITIES[tier])))]
            income = self.rand_amount(*p.income_rupees) // 100
            tenure_days = int(self.rng.integers(60, 3650))
            joined = self.start - timedelta(days=tenure_days)
            cid = self.uid(joined)
            n_dev = 1 if self.rng.random() < 0.6 else 2
            devices = [f"dev-{self.uid(joined)[-12:]}" for _ in range(n_dev)]
            phone = str(int(self.rng.integers(6, 10))) + "".join(
                str(d) for d in self.rng.integers(0, 10, 9)
            )
            cust = Customer(
                customer_id=cid,
                username=username,
                first_name=first,
                last_name=last,
                persona=persona,
                dob=dob.isoformat(),
                age=age,
                city=city,
                city_tier=tier,
                lat=lat,
                lon=lon,
                employment_type=p.employment,
                monthly_income_minor=income * 100,
                income_band=income_band(income),
                age_band=age_band(age),
                tier="PREMIER" if persona == "high_earner" else "STANDARD",
                joined_at=joined,
                email=f"{username}@example.com",
                phone=phone,
                salary_day=int(self.rng.choice([1, 1, 1, 5, 7, 28])),
                login_hours=p.login_hours,
                devices=devices,
            )
            self.customers.append(cust)
            self._open_accounts(cust)

    def _open_accounts(self, cust: Customer) -> None:
        p = C.PERSONAS[cust.persona]
        months_income = self.rng.uniform(*p.opening_months_income)
        opening = int(cust.monthly_income_minor * months_income) // 100 * 100
        acct = Account(
            self.uid(cust.joined_at),
            cust.customer_id,
            self.account_number("5021"),
            p.account_type,
            cust.joined_at,
            opening,
            p.account_type.title(),
        )
        self.accounts[acct.account_id] = acct
        cust.primary_account = acct.account_id
        if self.rng.random() < SECOND_ACCOUNT_SHARE.get(cust.persona, 0.0):
            sav = Account(
                self.uid(cust.joined_at),
                cust.customer_id,
                self.account_number("5021"),
                "SAVINGS",
                cust.joined_at,
                opening // 2 // 100 * 100,
                "Savings",
            )
            self.accounts[sav.account_id] = sav
            cust.savings_account = sav.account_id

    # ---------------------------------------------------------------- payees
    def external_account(
        self, holder: str, bank: str | None = None, mule: bool = False
    ) -> tuple[str, str]:
        bank = bank or C.EXTERNAL_BANKS[int(self.rng.integers(len(C.EXTERNAL_BANKS)))]
        number = self.account_number(str(int(self.rng.integers(1, 10))))
        self.external_accounts[(bank, number)] = {
            "bank_code": bank,
            "account_number": number,
            "holder_name": holder,
            "status": "ACTIVE",
            "is_mule": mule,
        }
        return bank, number

    def random_person_name(self) -> str:
        first = C.FIRST_NAMES[int(self.rng.integers(len(C.FIRST_NAMES)))]
        last = C.LAST_NAMES[int(self.rng.integers(len(C.LAST_NAMES)))]
        return f"{first} {last}"

    def name_check(self, holder: str) -> tuple[str, str, int]:
        """Pick what the customer typed and the resulting name-check outcome."""
        r = self.rng.random()
        first = holder.partition(" ")[0]
        if r < 0.86:
            return holder, "MATCH", int(self.rng.integers(90, 101))
        if r < 0.97:
            return first, "CLOSE_MATCH", int(self.rng.integers(70, 90))  # nickname / first name
        return self.random_person_name(), "NO_MATCH", int(self.rng.integers(20, 70))

    def add_payee(
        self,
        cust: Customer,
        created: datetime,
        purpose: str,
        *,
        holder: str | None = None,
        bank: str | None = None,
        number: str | None = None,
        internal_account: Account | None = None,
        typed: str | None = None,
        result: str | None = None,
        score: int | None = None,
    ) -> Payee:
        if internal_account is not None:
            owner = next(c for c in self.customers if c.customer_id == internal_account.customer_id)
            holder = owner.display_name
            bank, number = C.AURORA_BANK_CODE, internal_account.account_number
        elif number is None:
            holder = holder or self.random_person_name()
            bank, number = self.external_account(holder, bank)
        assert holder is not None and bank is not None and number is not None
        if result is None:
            typed, result, score = self.name_check(holder)
        payee = Payee(
            self.uid(created),
            cust.customer_id,
            typed or holder,
            holder,
            number,
            bank,
            internal_account is not None,
            internal_account.account_id if internal_account else None,
            result,
            score if score is not None else 95,
            created,
            purpose,
            no_match_acknowledged=result == "NO_MATCH",
        )
        self.payees[payee.payee_id] = payee
        cust.payees.append(payee.payee_id)
        if created >= self.start:
            self.add_intent(
                created,
                "PAYEE_ADD",
                cust.customer_id,
                payee_id=payee.payee_id,
                device=cust.devices[0],
                city=cust.city,
            )
        return payee

    def build_payees(self) -> None:
        primaries = [self.accounts[c.primary_account] for c in self.customers]
        for cust in self.customers:
            p = C.PERSONAS[cust.persona]
            n = int(self.rng.integers(p.payees[0], p.payees[1] + 1))
            if p.rent_rupees:
                self.add_payee(
                    cust,
                    self.start - timedelta(days=int(self.rng.integers(30, 900))),
                    "RENT",
                    holder=self.random_person_name(),
                )
                n -= 1
            for _ in range(max(n, 1)):
                window = self.rng.random() < 0.3
                created = (
                    self.start
                    + timedelta(days=float(self.rng.uniform(0, 30 * self.cfg.months - 5)))
                    if window
                    else self.start - timedelta(days=int(self.rng.integers(10, 1200)))
                )
                if self.rng.random() < 0.35 and len(primaries) > 1:
                    other = primaries[int(self.rng.integers(len(primaries)))]
                    if other.customer_id != cust.customer_id:
                        self.add_payee(cust, created, "FAMILY", internal_account=other)
                        continue
                self.add_payee(cust, created, "FAMILY" if self.rng.random() < 0.6 else "FRIEND")

    # ---------------------------------------------------------------- activity
    def plan_month(self, cust: Customer, m: date) -> None:
        p = C.PERSONAS[cust.persona]
        dim = days_in_month(m)
        acct = cust.primary_account
        # income
        if p.income_kind in ("SALARY", "PENSION"):
            day = min(cust.salary_day, dim)
            amt = int(cust.monthly_income_minor * self.rng.normal(1.0, 0.02)) // 100 * 100
            channel = "SALARY" if p.income_kind == "SALARY" else "PENSION"
            payer = "Aurora Payroll Services" if channel == "SALARY" else "Pension Disbursal Office"
            self.add_intent(
                ist(m + timedelta(days=day - 1), 9, int(self.rng.integers(0, 59))),
                "TXN",
                cust.customer_id,
                account_id=acct,
                direction="CR",
                amount=amt,
                channel=channel,
                merchant=payer,
                merchant_code="",
            )
        elif p.income_kind == "IRREGULAR":
            k = int(self.rng.integers(3, 8))
            total = cust.monthly_income_minor * self.rng.lognormal(0, 0.35)
            for share in self.rng.dirichlet(np.ones(k)):
                d = m + timedelta(days=int(self.rng.integers(0, dim)))
                self.add_intent(
                    self.rand_time(d, (10, 20)),
                    "TXN",
                    cust.customer_id,
                    account_id=acct,
                    direction="CR",
                    amount=max(100_00, int(total * share) // 100 * 100),
                    channel="UPI_IN",
                    merchant="Business receipts",
                    merchant_code="",
                )
        else:  # ALLOWANCE
            for _ in range(int(self.rng.integers(1, 3))):
                d = m + timedelta(days=int(self.rng.integers(0, dim)))
                self.add_intent(
                    self.rand_time(d, (9, 21)),
                    "TXN",
                    cust.customer_id,
                    account_id=acct,
                    direction="CR",
                    amount=int(cust.monthly_income_minor * self.rng.uniform(0.4, 0.8)) // 100 * 100,
                    channel="UPI_IN",
                    merchant="Family support",
                    merchant_code="",
                )
        # fixed obligations
        if p.emi_rupees:
            self.add_intent(
                ist(m + timedelta(days=4), 6),
                "TXN",
                cust.customer_id,
                account_id=acct,
                direction="DR",
                amount=self._fixed(cust, "emi", p.emi_rupees),
                channel="ECS",
                merchant="Aurora Loan EMI",
                merchant_code="6012",
            )
        if p.sip_rupees:
            self.add_intent(
                ist(m + timedelta(days=9), 7),
                "TXN",
                cust.customer_id,
                account_id=acct,
                direction="DR",
                amount=self._fixed(cust, "sip", p.sip_rupees),
                channel="ECS",
                merchant="Aurora Mutual Fund SIP",
                merchant_code="6211",
            )
        if p.insurance_rupees:
            self.add_intent(
                ist(m + timedelta(days=14), 7),
                "TXN",
                cust.customer_id,
                account_id=acct,
                direction="DR",
                amount=self._fixed(cust, "ins", p.insurance_rupees),
                channel="ECS",
                merchant="Shield Life Insurance",
                merchant_code="6300",
            )
        # discretionary spends with an Oct–Nov festival spike
        festive = m.month in (10, 11)
        for s in p.spends:
            lam = s.per_month * (
                1.6 if festive and s.category in ("Shopping", "Dining", "Travel") else 1.0
            )
            for _ in range(int(self.rng.poisson(lam))):
                d = m + timedelta(days=int(self.rng.integers(0, dim)))
                if s.channel == "ATM":
                    self.add_intent(
                        self.rand_time(d, (9, 21)),
                        "TXN",
                        cust.customer_id,
                        account_id=acct,
                        direction="DR",
                        amount=self.rand_amount(*s.amount_rupees) // 10000 * 10000 or 100000,
                        channel="ATM",
                        merchant="Aurora ATM",
                        merchant_code="",
                    )
                    continue
                merchants = C.MERCHANTS[s.merchant_code]
                self.add_intent(
                    self.rand_time(d, cust.login_hours),
                    "TXN",
                    cust.customer_id,
                    account_id=acct,
                    direction="DR",
                    amount=self.rand_amount(*s.amount_rupees),
                    channel=s.channel,
                    merchant=merchants[int(self.rng.integers(len(merchants)))],
                    merchant_code=s.merchant_code,
                )
        if self.rng.random() < 0.2:
            d = m + timedelta(days=int(self.rng.integers(0, dim)))
            self.add_intent(
                self.rand_time(d, (10, 18)),
                "TXN",
                cust.customer_id,
                account_id=acct,
                direction="CR",
                amount=self.rand_amount(200, 3000),
                channel="REFUND",
                merchant="UrbanWear",
                merchant_code="5651",
            )
        if m.month in (3, 6, 9, 12):
            self.add_intent(
                ist(m + timedelta(days=dim - 1), 23, 30),
                "TXN",
                cust.customer_id,
                account_id=acct,
                direction="CR",
                amount=0,
                channel="INTEREST",
                merchant="Aurora Bank interest",
                merchant_code="",
                interest_bps=88,
            )
        # rent and payee transfers
        payees = [self.payees[pid] for pid in cust.payees]
        if p.rent_rupees:
            rent_payee = next(x for x in payees if x.purpose == "RENT")
            rent = self._fixed(cust, "rent", p.rent_rupees)
            self.plan_transfer(cust, rent_payee, ist(m + timedelta(days=2), 10, 15), rent, "Rent")
        others = [x for x in payees if x.purpose in ("FAMILY", "FRIEND")]
        for _ in range(int(self.rng.integers(*p.payee_transfers_per_month)) if others else 0):
            payee = others[int(self.rng.integers(len(others)))]
            d = m + timedelta(days=int(self.rng.integers(0, dim)))
            ts = self.rand_time(d, cust.login_hours)
            if payee.created_at > ts:
                ts = payee.created_at + timedelta(seconds=int(self.rng.integers(300, 5400)))
                if ts > self.end:
                    continue
            # 3% of genuine payments are unusually large (emergencies, big purchases).
            frac = self.rng.uniform(0.02, 0.15) * (
                self.rng.uniform(3, 8) if self.rng.random() < 0.03 else 1.0
            )
            amt = max(100_00, int(cust.monthly_income_minor * frac) // 100 * 100)
            cust.typical_payee_amounts.append(amt)
            self.plan_transfer(
                cust,
                payee,
                ts,
                amt,
                "Family support" if payee.purpose == "FAMILY" else "Split bill",
            )
        if cust.savings_account and self.rng.random() < 0.7:
            amt = int(cust.monthly_income_minor * self.rng.uniform(0.05, 0.2)) // 100 * 100
            self.plan_transfer(
                cust,
                None,
                self.rand_time(
                    m + timedelta(days=min(dim - 1, cust.salary_day + 1)), cust.login_hours
                ),
                amt,
                "Move to savings",
            )
        # Genuine "noise" so fraud signals are not trivially separable: customers change
        # phones, reset passwords and travel, and these must not look like fraud by themselves.
        if self.rng.random() < 0.05:
            d = m + timedelta(days=int(self.rng.integers(0, dim)))
            new_dev = f"dev-{self.uid(ist(d, 9))[-12:]}"
            cust.devices.append(new_dev)
            self.plan_login(
                cust,
                self.rand_time(d, cust.login_hours),
                device=new_dev,
                failed_before=int(self.rng.integers(0, 3)),
            )
        if self.rng.random() < 0.02:
            d = m + timedelta(days=int(self.rng.integers(0, dim)))
            self.add_intent(
                self.rand_time(d, cust.login_hours),
                "PASSWORD",
                cust.customer_id,
                device=cust.devices[-1],
            )
        # logins
        n_logins = int(self.rng.integers(10, 30))
        for _ in range(n_logins):
            d = m + timedelta(days=int(self.rng.integers(0, dim)))
            self.plan_login(cust, self.rand_time(d, cust.login_hours))

    def _fixed(self, cust: Customer, key: str, rng_rupees: tuple[int, int]) -> int:
        # Stable per customer: derive from customer id so every month uses the same amount.
        h = int(cust.customer_id.replace("-", "")[-8:], 16)
        lo, hi = rng_rupees
        return (lo + h % max(1, hi - lo)) // 100 * 100 * 100

    def plan_login(
        self,
        cust: Customer,
        ts: datetime,
        *,
        device: str | None = None,
        city: str | None = None,
        failed_before: int | None = None,
    ) -> Intent:
        dev = device or (cust.devices[0] if self.rng.random() < 0.85 else cust.devices[-1])
        where = city or (
            cust.city
            if self.rng.random() < 0.96
            else C.CITIES[1][int(self.rng.integers(len(C.CITIES[1])))][0]
        )
        fails = (
            failed_before if failed_before is not None else (1 if self.rng.random() < 0.03 else 0)
        )
        for k in range(fails):
            self.add_intent(
                ts - timedelta(seconds=40 * (fails - k)),
                "LOGIN_FAILED",
                cust.customer_id,
                device=dev,
                city=where,
            )
        return self.add_intent(ts, "LOGIN", cust.customer_id, device=dev, city=where)

    def plan_transfer(
        self,
        cust: Customer,
        payee: Payee | None,
        ts: datetime,
        amount: int,
        reference: str,
        *,
        device: str | None = None,
        city: str | None = None,
        fraud: dict[str, Any] | None = None,
        amount_frac: float | None = None,
        questionnaire: bool = False,
        login: bool = True,
    ) -> None:
        if login:
            self.plan_login(
                cust,
                ts - timedelta(minutes=int(self.rng.integers(1, 8))),
                device=device,
                city=city,
                failed_before=0,
            )
        if payee is None:
            ttype, dest = "OWN", cust.savings_account
        elif payee.is_internal:
            ttype, dest = "INTERNAL", payee.internal_account_id
        else:
            ttype, dest = "EXTERNAL", None
        self.add_intent(
            ts,
            "TRANSFER",
            cust.customer_id,
            account_id=cust.primary_account,
            payee_id=payee.payee_id if payee else None,
            dest_account_id=dest,
            type=ttype,
            amount=amount,
            amount_frac=amount_frac,
            reference=reference,
            device=device or cust.devices[0],
            city=city or cust.city,
            questionnaire=questionnaire,
            fraud=fraud,
        )

    # ---------------------------------------------------------------- replay
    def replay(self) -> dict[str, list[dict[str, Any]]]:
        """Apply intents in time order; debits that would overdraw are skipped."""
        bal = {a.account_id: a.opening_balance_minor for a in self.accounts.values()}
        out: dict[str, list[dict[str, Any]]] = {
            k: []
            for k in (
                "transactions",
                "transfers",
                "logins",
                "password_changes",
                "payee_events",
                "fraud_labels",
            )
        }
        heap = list(self.intents)
        heapq.heapify(heap)
        cust_by_id = {c.customer_id: c for c in self.customers}
        while heap:
            it = heapq.heappop(heap)
            if it.ts > self.end or it.ts < self.start:
                continue
            d = it.data
            if it.kind == "TXN":
                amt = d["amount"]
                if d["channel"] == "INTEREST":
                    amt = bal[d["account_id"]] * d["interest_bps"] // 10_000
                    if amt <= 0:
                        continue
                if d["direction"] == "DR":
                    if bal[d["account_id"]] < amt:
                        continue
                    bal[d["account_id"]] -= amt
                else:
                    bal[d["account_id"]] += amt
                out["transactions"].append(
                    self._txn_row(
                        it,
                        d["account_id"],
                        d["direction"],
                        amt,
                        d["channel"],
                        d["merchant"],
                        d["merchant_code"],
                        bal[d["account_id"]],
                    )
                )
            elif it.kind == "TRANSFER":
                self._apply_transfer(it, bal, out, cust_by_id)
            elif it.kind in ("LOGIN", "LOGIN_FAILED"):
                out["logins"].append(
                    {
                        "login_id": self.uid(it.ts),
                        "customer_id": it.customer_id,
                        "occurred_at": it.ts,
                        "success": it.kind == "LOGIN",
                        "device_id": d["device"],
                        "city": d["city"],
                        "ip": self._ip(),
                    }
                )
            elif it.kind == "PASSWORD":
                out["password_changes"].append(
                    {"customer_id": it.customer_id, "occurred_at": it.ts, "device_id": d["device"]}
                )
            elif it.kind == "PAYEE_ADD":
                out["payee_events"].append(
                    {
                        "payee_id": d["payee_id"],
                        "customer_id": it.customer_id,
                        "occurred_at": it.ts,
                        "device_id": d["device"],
                        "city": d["city"],
                    }
                )
        return out

    def _ip(self) -> str:
        a, b, c = (int(x) for x in self.rng.integers(1, 255, 3))
        return f"10.{a}.{b}.{c}"

    def _txn_row(
        self,
        it: Intent,
        account_id: str,
        direction: str,
        amount: int,
        channel: str,
        merchant: str,
        merchant_code: str,
        balance_after: int,
        transfer_id: str | None = None,
        counterparty: str | None = None,
    ) -> dict[str, Any]:
        return {
            "txn_id": self.uid(it.ts),
            "customer_id": self.accounts[account_id].customer_id,
            "account_id": account_id,
            "direction": direction,
            "amount_minor": amount,
            "channel": channel,
            "merchant": merchant,
            "merchant_code": merchant_code,
            "occurred_at": it.ts,
            "balance_after_minor": balance_after,
            "transfer_id": transfer_id,
            "counterparty": counterparty,
        }

    def _apply_transfer(
        self,
        it: Intent,
        bal: dict[str, int],
        out: dict[str, list[dict[str, Any]]],
        cust_by_id: dict[str, Customer],
    ) -> None:
        d = it.data
        src = d["account_id"]
        before = bal[src]
        amount = d["amount"]
        if d.get("amount_frac") is not None:
            amount = int(before * d["amount_frac"]) // 100 * 100
        fee, tax = fee_for_external(amount) if d["type"] == "EXTERNAL" else (0, 0)
        if d.get("fraud") and before < amount + fee + tax:
            # A fraudster takes what is there rather than giving up.
            amount = int(before * 0.9) // 100 * 100
            fee, tax = fee_for_external(amount) if d["type"] == "EXTERNAL" else (0, 0)
        if amount < 100 or before < amount + fee + tax:
            return
        tid = self.uid(it.ts)
        bal[src] -= amount + fee + tax
        payee = self.payees.get(d["payee_id"]) if d["payee_id"] else None
        name = payee.display_name if payee else "Own account"
        out["transactions"].append(
            self._txn_row(
                it,
                src,
                "DR",
                amount,
                "TRANSFER",
                name,
                "",
                bal[src] + fee + tax,
                tid,
                payee.payee_id if payee else d["dest_account_id"],
            )
        )
        if fee:
            out["transactions"].append(
                self._txn_row(
                    it, src, "DR", fee + tax, "FEE", "Transfer fee incl. GST", "", bal[src], tid
                )
            )
        if d["dest_account_id"]:
            bal[d["dest_account_id"]] += amount
            sender = cust_by_id[it.customer_id].display_name
            out["transactions"].append(
                self._txn_row(
                    it,
                    d["dest_account_id"],
                    "CR",
                    amount,
                    "TRANSFER",
                    sender,
                    "",
                    bal[d["dest_account_id"]],
                    tid,
                    src,
                )
            )
        fraud = d.get("fraud") or {}
        out["transfers"].append(
            {
                "transfer_id": tid,
                "customer_id": it.customer_id,
                "source_account_id": src,
                "destination_account_id": d["dest_account_id"],
                "payee_id": d["payee_id"],
                "type": d["type"],
                "amount_minor": amount,
                "fee_minor": fee,
                "tax_minor": tax,
                "reference": d["reference"][:35],
                "occurred_at": it.ts,
                "device_id": d["device"],
                "city": d["city"],
                "questionnaire_flag": bool(d["questionnaire"]),
                "balance_before_minor": before,
                "is_fraud": bool(fraud),
                "scenario": fraud.get("scenario"),
                "subtle": bool(fraud.get("subtle")),
                "status": "COMPLETED",
            }
        )
        if fraud:
            out["fraud_labels"].append(
                {
                    "entity_type": "TRANSFER",
                    "entity_id": tid,
                    "label": fraud["label"],
                    "source": "SYNTHETIC",
                    "scenario": fraud["scenario"],
                    "labelled_at": it.ts + timedelta(days=2),
                }
            )

    # ---------------------------------------------------------------- derived tables
    def clickstream(
        self, logins: list[dict[str, Any]], consents: dict[str, set[str]]
    ) -> list[dict[str, Any]]:
        pages = [
            "/app",
            "/app/transactions",
            "/app/payees",
            "/app/transfer",
            "/app/security",
            "/app/products",
            "/app/privacy",
        ]
        page_w = np.array([0.35, 0.22, 0.1, 0.13, 0.05, 0.12, 0.03])
        products = [p for fam in C.PRODUCT_CODES.values() for p in fam]
        rows: list[dict[str, Any]] = []
        persona = {c.customer_id: c.persona for c in self.customers}
        for lg in logins:
            if not lg["success"] or "ANALYTICS" not in consents.get(lg["customer_id"], set()):
                continue
            sid = self.uid(lg["occurred_at"])
            t = lg["occurred_at"]
            device_type = "mobile" if self.rng.random() < 0.7 else "desktop"
            seq: list[tuple[str, str, str | None]] = [("session_start", "/app", None)]
            for _ in range(int(self.rng.integers(2, 6))):
                page = pages[int(self.rng.choice(len(pages), p=page_w))]
                seq.append(("page_view", page, None))
                if page == "/app/products":
                    aff = C.PERSONAS[persona[lg["customer_id"]]].product_affinity
                    fam = max(aff, key=lambda f: aff[f] * self.rng.random())
                    seq.append(
                        (
                            "product_view",
                            f"/app/products/{fam.lower()}",
                            C.PRODUCT_CODES[fam][int(self.rng.integers(len(C.PRODUCT_CODES[fam])))],
                        )
                    )
                elif page == "/app" and self.rng.random() < 0.5:
                    seq.append(
                        ("reco_impression", "/app", products[int(self.rng.integers(len(products)))])
                    )
            seq.append(("session_end", seq[-1][1], None))
            for name, page, product in seq:
                t = t + timedelta(seconds=int(self.rng.integers(5, 120)))
                rows.append(
                    {
                        "event_id": self.uid(t),
                        "customer_id": lg["customer_id"],
                        "session_id": sid,
                        "event_name": name,
                        "page": page,
                        "product_id": product,
                        "occurred_at": t,
                        "device_type": device_type,
                    }
                )
        return rows

    def consents(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for i, c in enumerate(self.customers):
            granted = set()
            for purpose, p in (
                ("ANALYTICS", 0.75),
                ("PERSONALISATION", 0.65),
                ("ASSISTANT_HISTORY", 0.5),
            ):
                if i < len(C.DEMO_CUSTOMERS) or self.rng.random() < p:
                    granted.add(purpose)
            out[c.customer_id] = granted
        return out

    def products(
        self, txns: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Holdings, risk profiles and adoption labels."""
        holdings: list[dict[str, Any]] = []
        risk: list[dict[str, Any]] = []
        labels: list[dict[str, Any]] = []
        all_products = [p for fam in C.PRODUCT_CODES.values() for p in fam]
        fit = PRODUCT_FIT
        for c in self.customers:
            p = C.PERSONAS[c.persona]
            held: set[str] = set()
            if p.emi_rupees:
                held.add(
                    "LN-HOME"
                    if c.persona == "family"
                    else ("LN-CAR" if self.rng.random() < 0.5 else "LN-PERSONAL")
                )
            if p.sip_rupees:
                held.add("MF-INDEX" if self.rng.random() < 0.6 else "MF-ELSS")
            if p.insurance_rupees:
                held.add("INS-HEALTH" if c.persona in ("retiree", "family") else "INS-TERM")
            if c.persona == "retiree" and self.rng.random() < 0.8:
                held.add(["FD-1Y", "FD-3Y", "FD-5Y"][int(self.rng.integers(3))])
            for code in sorted(held):
                holdings.append(
                    {
                        "customer_id": c.customer_id,
                        "product_code": code,
                        "opened_at": c.joined_at + timedelta(days=int(self.rng.integers(10, 400))),
                        "status": "ACTIVE",
                    }
                )
            if self.rng.random() < 0.4 or c.username in ("meera.iyer", "asha.verma"):
                answers = [
                    int(np.clip(self.rng.integers(1, 6) + p.risk_answer_bias, 1, 5))
                    for _ in range(8)
                ]
                if c.username == "meera.iyer":
                    answers = [1, 2, 1, 2, 1, 1, 2, 1]
                score = sum(answers)
                risk.append(
                    {
                        "customer_id": c.customer_id,
                        "answers": answers,
                        "score": score,
                        "category": risk_category(score),
                        "created_at": self.end - timedelta(days=int(self.rng.integers(5, 150))),
                    }
                )
            for code in all_products:
                if code in held:
                    continue
                prob = 0.22 * fit.get(c.persona, {}).get(code, 0.05)
                adopted = self.rng.random() < prob
                if self.rng.random() < 0.2:  # 20% label noise (SPEC 19)
                    adopted = self.rng.random() < 0.04
                labels.append(
                    {"customer_id": c.customer_id, "product_code": code, "adopted": adopted}
                )
        return holdings, risk, labels

    # ---------------------------------------------------------------- run
    def run(self) -> dict[str, list[dict[str, Any]]]:
        self.build_customers()
        self.build_payees()
        for cust in self.customers:
            for m in self.months:
                self.plan_month(cust, m)
        inject_fraud(self)
        tables = self.replay()
        consents = self.consents()
        tables["clickstream"] = self.clickstream(tables["logins"], consents)
        holdings, risk, labels = self.products(tables["transactions"])
        tables["product_holdings"] = holdings
        tables["risk_profiles"] = risk
        tables["adoption_labels"] = labels
        tables["consents"] = [
            {"customer_id": cid, "purpose": p, "granted": p in g}
            for cid, g in consents.items()
            for p in ("ANALYTICS", "PERSONALISATION", "ASSISTANT_HISTORY")
        ]
        tables["customers"] = [
            {
                "customer_id": c.customer_id,
                "username": c.username,
                "display_name": c.display_name,
                "persona": c.persona,
                "dob": c.dob,
                "age_band": c.age_band,
                "city": c.city,
                "city_tier": c.city_tier,
                "lat": c.lat,
                "lon": c.lon,
                "employment_type": c.employment_type,
                "income_band": c.income_band,
                "monthly_income_minor": c.monthly_income_minor,
                "tier": c.tier,
                "joined_at": c.joined_at,
                "email": c.email,
                "phone": c.phone,
                "usual_login_hour": (c.login_hours[0] + c.login_hours[1]) // 2,
                "primary_device": c.devices[0],
            }
            for c in self.customers
        ]
        tables["accounts"] = [
            {
                "account_id": a.account_id,
                "customer_id": a.customer_id,
                "account_number": a.account_number,
                "type": a.type,
                "opened_at": a.opened_at,
                "opening_balance_minor": a.opening_balance_minor,
                "nickname": a.nickname,
            }
            for a in self.accounts.values()
        ]
        tables["payees"] = [
            {
                "payee_id": p.payee_id,
                "customer_id": p.customer_id,
                "display_name": p.display_name,
                "holder_name": p.holder_name,
                "account_number": p.account_number,
                "bank_code": p.bank_code,
                "is_internal": p.is_internal,
                "internal_account_id": p.internal_account_id,
                "name_check_result": p.name_check_result,
                "name_check_score": p.name_check_score,
                "no_match_acknowledged": p.no_match_acknowledged,
                "created_at": p.created_at,
                "purpose": p.purpose,
            }
            for p in self.payees.values()
        ]
        tables["external_accounts"] = list(self.external_accounts.values())
        tables["devices"] = [
            {"customer_id": c.customer_id, "device_id": d, "first_seen": c.joined_at}
            for c in self.customers
            for d in c.devices
        ]
        return tables


def risk_category(score: int) -> str:
    """8–40 → five bands (SPEC UC-07)."""
    if score <= 14:
        return "CONSERVATIVE"
    if score <= 20:
        return "MODERATELY_CONSERVATIVE"
    if score <= 27:
        return "MODERATE"
    if score <= 33:
        return "MODERATELY_AGGRESSIVE"
    return "AGGRESSIVE"


# Persona → product adoption propensity (0–1). Drives synthetic adoption labels.
PRODUCT_FIT: dict[str, dict[str, float]] = {
    "young_pro": {
        "MF-INDEX": 0.9,
        "MF-ELSS": 0.8,
        "LN-CAR": 0.5,
        "LN-PERSONAL": 0.45,
        "INS-TERM": 0.55,
        "SV-HIGHYIELD": 0.4,
        "MF-HYBRID": 0.4,
        "FD-1Y": 0.15,
    },
    "family": {
        "LN-HOME": 0.85,
        "INS-HEALTH": 0.75,
        "INS-TERM": 0.7,
        "LN-EDU": 0.5,
        "RD-1Y": 0.45,
        "LN-CAR": 0.4,
        "FD-3Y": 0.3,
        "MF-HYBRID": 0.25,
    },
    "student": {"LN-EDU": 0.85, "SV-HIGHYIELD": 0.35, "RD-1Y": 0.3, "MF-INDEX": 0.2},
    "trader": {
        "SV-SWEEP": 0.8,
        "MF-LIQUID": 0.7,
        "LN-PERSONAL": 0.45,
        "INS-HEALTH": 0.35,
        "FD-1Y": 0.3,
    },
    "retiree": {
        "FD-1Y": 0.75,
        "FD-3Y": 0.8,
        "FD-5Y": 0.6,
        "GOV-BOND": 0.75,
        "INS-HEALTH": 0.6,
        "MF-DEBT": 0.45,
        "SV-SWEEP": 0.4,
    },
    "high_earner": {
        "MF-INDEX": 0.85,
        "MF-HYBRID": 0.6,
        "GOV-BOND": 0.45,
        "MF-ELSS": 0.7,
        "SV-SWEEP": 0.55,
        "INS-TERM": 0.5,
        "LN-HOME": 0.35,
    },
}
