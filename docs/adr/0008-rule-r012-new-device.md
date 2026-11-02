# ADR 0008 — Rule R012: a sizeable payment from a new device

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

SPEC 13 lists "new device or location" as trigger 3. The seed rules cover a new device only together with a first payment to the payee (R003), and a new location only at night with a large amount (R011). The first model was trained on unrealistically clean data, where only fraudsters ever used new devices. After the generator was made realistic (genuine phone changes, password resets, travel and occasional large legitimate payments), the model no longer escalates fixture S8 ("subtle": new device only, normal amount, established payee). The rules alone also allowed it.

## Decision

Add **R012**: `new_device_24h == true AND amount_minor >= ₹10,000 → +300` (STEP_UP). It ships as **ruleset v2**, created by migration 0003 with `activated_by = seed`. The SPEC's seed set stays intact as v1. Later changes follow the normal governance flow (draft → backtest → approve).

## Consequences

- Payments of ₹10,000 or more from a device seen within 24 hours get a step-up (safety questions plus OTP). That is acceptable friction, in line with common device-binding practice.
- Fixture S8: rules-only band ALLOW → **STEP_UP** (reason R012). The full-engine band stays STEP_UP.
- `DEFAULT_RULES = SEED_RULES + ADDITIONAL_RULES` is used for baselines, backfill and tests, so offline evaluation matches production.
