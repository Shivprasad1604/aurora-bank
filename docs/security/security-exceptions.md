# Security findings and exceptions

The release gate is **0 open high or critical findings** (SPEC §20). This page records every scan result and every exception, with its justification and an expiry. Exceptions are narrow: they name one advisory, rule or value, never a whole file or tool.

## Scan results (2026-11-08)

| Scanner | Scope | Result |
|---|---|---|
| bandit (`-ll`) | All Python services and libs | 0 high. 6 medium, all reviewed false positives, marked `# nosec` with a reason (below). |
| pip-audit (`--strict`) | Locked Python dependencies | 0 known vulnerabilities |
| pnpm audit (`--audit-level high`) | JS workspace | 0 high/critical after upgrades and overrides; 2 high excepted (below); 16 moderate |
| Semgrep (`p/python`, `p/typescript`, `p/secrets`) | Whole repository | 1 finding (unverified JWT decode) **fixed** |
| gitleaks | Full git history | 0 leaks; one public dev placeholder allow-listed by exact value (below) |
| Trivy (HIGH/CRITICAL, `--ignore-unfixed`, vulnerability scanner) | 5 release images | **0** in every image, after applying OS security updates at build time |
| ZAP baseline | http://localhost:8000 | **0 FAIL**, 63 PASS, 5 low or informational WARN (below) |

## Fixed in Phase 9
- **Semgrep `unverified-jwt-decode`, in the BFF OIDC callback.** The ID token was validated, then decoded a second time without verification to read its nonce. `JwtValidator.validate_claims` now returns the verified claims, so there is no unverified decode.
- **Vitest 2 → 3, tinypool ≥ 2.1.2, Vite ≥ 6.4.4.** This clears the critical prototype-pollution and file-read issues in test tooling.
- **zod 3 → 4.6.6** in the web app (memory exhaustion on oversized input), with `@hookform/resolvers` 5. For Lighthouse's `chromium-bidi`, zod is pinned to 4.6.6 with an override.
- **basic-ftp ≥ 6.2.1** via an override (Lighthouse → puppeteer → proxy-agent).

## Exceptions

| Id | Finding | Where | Why it is acceptable | Review by |
|---|---|---|---|---|
| GHSA-jmr9-qjv8-65gv, GHSA-7pqw-9j4j-h8q3 | extract-zip ≤ 2.0.1: symlink path traversal and arbitrary write when extracting a malicious archive. **No fixed version exists.** | Dev dependency: `lighthouse → puppeteer-core → @puppeteer/browsers` | Only reachable when puppeteer downloads and unzips a browser. The Lighthouse gate passes Playwright's Chromium explicitly (`chromePath`), so nothing is downloaded or extracted. Never shipped: not in any image or the browser bundle. Listed in `package.json` → `pnpm.auditConfig.ignoreGhsas`. | 2027-02-01, or as soon as a patched extract-zip or a puppeteer without it is released |
| gitleaks generic-api-key | `PBIP_MASTER_KEY_B64` in `infra/compose/.env.example` | Public dev default | It is the base64 of the literal text `dev-only-master-key-32-bytes!!!!`, published on purpose so `make env` works locally. VMs use fresh random keys (deployment guide). The allow-list in `.gitleaks.toml` matches this exact value only. | Permanent (dev placeholder) |
| bandit B608 (×5) | String-built SQL | `intelligence` (assistant tools, analytics views, profile upsert, seed) | Identifiers come from code (dict maps, allow-lists, column constants); all values are bound parameters. Each line is reviewed and marked `# nosec B608`. | On change of those lines |
| bandit B108 | `/tmp` path | `intelligence.assistant` eval report | A CLI-only path for the eval report, because the app directory is read-only for the service user; overridable by env | On change |

## Trivy
- **Before:** each Python image had 49 HIGH and 7 CRITICAL, and the web image 62 HIGH and 3 CRITICAL. All were OS packages (Debian 12 and Alpine) with fixes already published, because the pinned base tags lag security updates.
- **Fix:** `apt-get upgrade` and `apk upgrade` at build time. The images now report **0 fixable HIGH or CRITICAL**.
- **Secret scanning in images:** Trivy's secret scanner flags text in third-party packages (example values in the Anthropic SDK docstrings, PEM header constants in google-auth). That is vendor code, not our secrets. The image gate therefore runs `--scanners vuln`; secrets are gated by gitleaks on our source and history.

## ZAP baseline
Passive scan of the running app; rules and justifications are in `infra/zap/zap-baseline.conf`. Result: **0 FAIL**. The warnings:

| Rule | Note |
|---|---|
| 10049 Non-storable content | API responses are `Cache-Control: no-store` on purpose (ASVS 8.1.1) |
| 10055 CSP directive without fallback | `style-src 'unsafe-inline'` for chart and layout styles; scripts remain `self` only |
| 10063 Permissions-Policy header not set | Set on the app shell by nginx; missing on some proxied API and auth responses. Low; tracked to add at the edge (Caddy). |
| 10109 Modern web application | Informational |
| 90004 Cross-Origin-Embedder-Policy missing | Low; the app embeds no cross-origin content. Tracked to add with COOP at the edge. |
