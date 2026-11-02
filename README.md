# PBIP — Personal Banking Intelligence Platform (Aurora Bank)

A simulated retail-banking platform under the fictional brand **Aurora Bank**, with a staff console
called **Aurora Ops**. It covers payments with a double-entry ledger, real-time fraud prevention,
fraud case management, customer behaviour analytics, product recommendations (loans, investments,
savings and insurance) and a read-only AI banking assistant.

> Synthetic data only. Fictional brand only. Not a real bank; not financial advice.

- Specification: [docs/SPEC.md](docs/SPEC.md) · Engineering rules: [CLAUDE.md](CLAUDE.md)
- Build status by phase: [docs/PROGRESS.md](docs/PROGRESS.md) · Decisions: [docs/adr/](docs/adr/)

## Quick start

Prerequisites: Docker (≥ 6 GB RAM allocated), [uv](https://docs.astral.sh/uv/), Node 20 with pnpm 9,
GNU make and bash (Git Bash on Windows).

```bash
uv sync && pnpm install     # Python 3.12 workspace + JS tooling
make up                     # start the stack and wait until healthy
make gen-data               # synthetic dataset → data/out/
make lint typecheck test    # quality gates
```

| Service | URL |
|---|---|
| Keycloak (realm `aurora`) | http://localhost:8081 |
| Mailpit (mock email) | http://localhost:8025 |
| MLflow | http://localhost:5000 |

## Scope

In scope: see SPEC Section 3.1. Out of scope: real payment rails, real SMS and email (mocked through
Mailpit), cards, onboarding and KYC (users are seeded), real investment orders, loan disbursement
(applications stop at `SUBMITTED`), and scheduled or recurring transfers and Kubernetes (both *Stretch*).
