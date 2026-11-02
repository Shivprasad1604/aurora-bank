## Summary

<!-- What changed and why. -->

## Acceptance criteria

<!-- e.g. UC04-AC1, UC05-AC3 — and the tests tagged with them. -->

## Tests

- [ ] Unit / property tests added or updated
- [ ] Integration / API tests added or updated
- [ ] `make lint typecheck test` green locally

## Screenshots

<!-- UI changes only. -->

## Threat-model impact

<!-- New data flows, trust boundaries, PII, authz changes? Update docs/security/threat-model.md. -->

## Migration safety

<!-- Backwards-compatible? Locks on large tables? Down migration tested? -->

## Checklist

- [ ] Money is integer minor units; no floats
- [ ] Authorization checked in BFF and service; queries scoped to the caller
- [ ] Audit events and metrics for state changes
- [ ] Contracts (`contracts/`) and docs updated
