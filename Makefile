# PBIP developer commands. Requires: docker, uv, pnpm, GNU make, bash.
SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

UV ?= uv
PNPM ?= pnpm
COMPOSE_FILE := infra/compose/docker-compose.yml
ENV_FILE := infra/compose/.env
SEED_ENV ?= $(ENV_FILE)

export PYTHONIOENCODING := utf-8
-include $(ENV_FILE)
COMPOSE := docker compose -f $(COMPOSE_FILE) --env-file $(ENV_FILE)
PY_PACKAGES := -p pbip_common -p pbip_features -p pbip_generator -p payments_core -p bff -p risk_engine -p intelligence -p fraud -p segmentation -p recommendations

.PHONY: ac-report clean dashboards demo-ato demo-reset demo-scam deploy-prod docs docs-screenshots down \
        e2e env eval-assistant eval-reco fmt gen-client gen-data gen-data-small help index-kb \
        lighthouse lint load load-prepare logs obs-check ps render-check resilience security \
        seed seed-hosted test test-cov test-live train-fraud train-segments typecheck up up-all up-infra \
        vercel-config zap

help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-18s %s\n",$$1,$$2}'

env: ## Create infra/compose/.env from the example if missing
	@test -f $(ENV_FILE) || (cp infra/compose/.env.example $(ENV_FILE) && echo "created $(ENV_FILE)")

up: env ## Start the core stack and wait until healthy
	$(COMPOSE) --profile core up -d --build --wait

up-infra: env ## Start only infrastructure (postgres, redis, keycloak, mailpit, mlflow)
	$(COMPOSE) --profile infra up -d --wait

up-all: env ## Start core + observability
	$(COMPOSE) --profile core --profile obs up -d --build --wait

down: ## Stop the stack (keeps volumes)
	$(COMPOSE) --profile core --profile infra --profile obs down

logs: ## Follow logs
	$(COMPOSE) --profile core logs -f --tail=200

ps: ## Show container status
	$(COMPOSE) --profile core --profile obs ps

fmt: ## Auto-format Python
	$(UV) run ruff format .
	$(UV) run ruff check --fix .

lint: ## ruff, import-linter, spectral, eslint, prettier
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	@if [ -f .importlinter ]; then $(UV) run lint-imports; fi
	$(PNPM) exec spectral lint contracts/openapi/*.yaml --ruleset contracts/.spectral.yaml --fail-severity=error
	$(PNPM) run lint

typecheck: ## mypy --strict, tsc --noEmit
	$(UV) run mypy $(PY_PACKAGES)
	$(PNPM) run typecheck

test: ## Unit + property + integration + API tests (Python and TS)
	$(UV) run pytest
	$(PNPM) run test

test-live: ## Tests against the running stack (needs make up + make seed)
	$(UV) run pytest tests/live -m live -p no:cacheprovider

test-cov: ## Tests with coverage report
	$(UV) run pytest --cov --cov-report=term-missing:skip-covered --cov-report=xml

gen-data: ## Generate the full synthetic dataset (1000 customers, 6 months)
	$(UV) run pbip-gen --customers 1000 --months 6 --seed 42 --out data/out

gen-data-small: ## Generate the small dataset (150 customers, 2 months)
	$(UV) run pbip-gen --small --out data/out-small

seed: ## Generate data and load it (DB + Keycloak users); safe to rerun
	$(UV) run pbip-gen --customers 1000 --months 6 --seed 42 --out data/out
	$(UV) run pbip-seed --data data/out --reset --env-file $(SEED_ENV)
	$(UV) run pbip-risk-seed --data data/out --env-file $(SEED_ENV)
	$(MAKE) train-fraud
	$(UV) run pbip-intel-seed --data data/out --reset --env-file $(SEED_ENV)
	$(MAKE) index-kb
	cd ml && $(UV) run python -m fraud.backfill --data ../data/out --model-version latest 	  --dsn postgresql://$(or $(POSTGRES_USER),pbip_admin):$(or $(POSTGRES_PASSWORD),change-me-admin)@localhost:$(or $(POSTGRES_HOST_PORT),5432)/pbip

seed-hosted: ## Seed the Render stack from this machine (infra/render/seed.env; no model training)
	@test -f infra/render/seed.env || (echo "copy infra/render/seed.env.example to infra/render/seed.env and fill it in" && exit 2)
	$(UV) run pbip-gen --customers 1000 --months 6 --seed 42 --out data/out
	$(UV) run pbip-seed --data data/out --reset --env-file infra/render/seed.env
	$(UV) run pbip-risk-seed --data data/out --env-file infra/render/seed.env
	$(UV) run pbip-intel-seed --data data/out --reset --env-file infra/render/seed.env

eval-reco: ## Offline recommendation evaluation (writes docs/testing/reco-eval.md)
	cd ml && $(UV) run python -m recommendations.evaluate --data ../data/out

train-segments: ## Segmentation report (writes docs/data/segments.md)
	cd ml && $(UV) run python -m segmentation.train --data ../data/out

train-fraud: ## Train, gate and register the fraud model in MLflow (writes ml/fraud/model_card.md)
	cd ml && $(UV) run python -m fraud.train --data ../data/out --mlflow-uri http://localhost:5000

clean: ## Remove caches and generated data
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov coverage.xml data/out data/out-small

gen-client: ## Regenerate the typed TS client from contracts/openapi
	$(PNPM) run gen:client

e2e: ## Playwright journeys + every-page axe scan + dashboard-vs-SQL (needs make up + make seed)
	$(UV) run python tests/e2e_fixtures.py
	$(PNPM) --filter @aurora/web exec playwright test

lighthouse: ## Lighthouse gate: performance >= 85, accessibility >= 95, LCP < 2 s (run make e2e first)
	$(PNPM) --filter @aurora/web exec node scripts/lighthouse.mjs

PROMTOOL = docker run --rm -v "$(CURDIR)/infra/observability:/etc/prometheus" -w /etc/prometheus 	--entrypoint promtool prom/prometheus:v3.1.0

obs-check: ## Validate Prometheus config and run the alert-rule unit tests (promtool)
	MSYS_NO_PATHCONV=1 $(PROMTOOL) check config prometheus.yml
	MSYS_NO_PATHCONV=1 $(PROMTOOL) test rules alert-rules.test.yml

dashboards: ## Regenerate the provisioned Grafana dashboards from tools/gen_dashboards.py
	$(UV) run python tools/gen_dashboards.py

K6 = docker run --rm -i --network pbip_default -v "$(CURDIR)/tests/load:/scripts" 	-v "$(CURDIR)/tests/load/results:/results" -w /scripts grafana/k6:0.57.0 run --quiet

load-prepare: ## Sign in 200 seeded customers for k6 (writes git-ignored session files)
	$(UV) run python tests/load/prepare.py --users 200

load: load-prepare ## k6 suites for SPEC §20 (needs make up + make seed); results in tests/load/results
	@mkdir -p tests/load/results
	@# Suites keep running when one misses its threshold, so every result is recorded.
	@# Order: sessions idle out after 15 min, and the service token is short-lived.
	-MSYS_NO_PATHCONV=1 $(K6) concurrency.js
	-MSYS_NO_PATHCONV=1 $(K6) transfers.js
	-MSYS_NO_PATHCONV=1 $(K6) read_apis.js
	-MSYS_NO_PATHCONV=1 $(K6) collect.js
	$(UV) run python tests/load/prepare.py --risk-only
	-MSYS_NO_PATHCONV=1 $(K6) risk.js
	@rm -f tests/load/.sessions.json tests/load/.risk.json

resilience: ## Scripted container stop/start: risk outage, Redis restart, network timeouts
	$(UV) run pytest tests/resilience -m live -p no:cacheprovider -v

demo-reset: ## Demo stack: reject held payments, unfreeze, close small cases, network defaults
	$(UV) run python tools/demo.py reset

demo-ato: ## Demo: account takeover for vikram.singh (new device → new payee → large payment)
	$(UV) run python tools/demo.py ato

demo-scam: ## Demo: scam payment for priya.nair (₹1,80,000, safety answers → HOLD)
	$(UV) run python tools/demo.py scam

security: ## SAST, SCA, secrets, image scan (HIGH/CRITICAL fail) and the authz/IDOR suites
	$(UV) run bandit -q -ll -r libs/pbip_common/src libs/pbip_features/src services/payments_core/src services/risk_engine/src services/intelligence/src services/bff/src data/generator/src
	$(UV) export --frozen --no-hashes --format requirements-txt --no-emit-workspace > .pip-audit-req.txt
	$(UV) run pip-audit -r .pip-audit-req.txt --strict; status=$$?; rm -f .pip-audit-req.txt; exit $$status
	$(PNPM) audit --audit-level high
	MSYS_NO_PATHCONV=1 docker run --rm -v "$(CURDIR):/src" semgrep/semgrep:1.99.0 semgrep scan --config p/python --config p/typescript --config p/secrets --error --quiet /src
	MSYS_NO_PATHCONV=1 docker run --rm -v "$(CURDIR):/repo" zricethezav/gitleaks:v8.21.2 detect --source /repo --no-banner
	for i in payments-core risk-engine intelligence bff web; do 	  MSYS_NO_PATHCONV=1 docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:0.58.1 	    image --quiet --scanners vuln --exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed pbip/$$i:dev || exit 1; 	done
	$(UV) run pytest -q -k "authz or idor or isolation or scoping or csrf"

zap: ## ZAP baseline (passive) against http://localhost:8000; report in infra/zap/zap-report.html
	MSYS_NO_PATHCONV=1 docker run --rm --add-host host.docker.internal:host-gateway 	  -v "$(CURDIR)/infra/zap:/zap/wrk:rw" ghcr.io/zaproxy/zaproxy:stable 	  zap-baseline.py -t http://host.docker.internal:8000 -c zap-baseline.conf -r zap-report.html -I

docs: ## Regenerate every generated doc (authz matrix, events, state machines, requirements, data dictionary, dashboards)
	$(UV) run python tools/authz_matrix.py
	$(UV) run python tools/event_catalogue.py
	$(UV) run python tools/state_diagrams.py
	$(UV) run python tools/requirements_doc.py
	$(UV) run python tools/data_dictionary.py
	$(UV) run python tools/gen_dashboards.py
	$(UV) run python tools/ac_report.py

docs-screenshots: ## Manual screenshots (docs/manual/img); run make e2e first for fresh sign-ins, make demo-scam for a case
	$(PNPM) --filter @aurora/web exec playwright test -c playwright.docs.config.ts

deploy-prod: ## On the Oracle VM: build, migrate, rolling restart, smoke test, roll back on failure (ADR 0021)
	infra/deploy/deploy.sh $(REF)

vercel-config: ## Write vercel.json: make vercel-config DOMAIN=203-0-113-7.sslip.io (or API=... AUTH=... for Render)
	@test -n "$(DOMAIN)" -o -n "$(API)" || (echo "usage: make vercel-config DOMAIN=<PBIP_DOMAIN>  or  API=<bff url> AUTH=<keycloak url>" && exit 2)
	$(UV) run python tools/vercel_config.py $(if $(DOMAIN),--domain $(DOMAIN),--api $(API) --auth $(AUTH))

render-check: ## Validate infra/render/render.yaml (service wiring, plans, secrets) without deploying
	$(UV) run pytest -q tests/unit/test_render_blueprint.py

ac-report: ## AC traceability: docs/testing/ac-traceability.md + PROGRESS table (fails on gaps)
	$(UV) run python tools/ac_report.py --check

index-kb: ## Embed data/kb into pgvector (MiniLM, inside the intelligence container)
	$(COMPOSE) exec -T intelligence python -m intelligence.assistant index-kb

eval-assistant: ## Golden + attack suites with the configured LLM provider (docs/testing/assistant-eval.md)
	@mkdir -p reports
	$(COMPOSE) exec -T intelligence python -m intelligence.assistant eval all \
	  > reports/assistant-eval.json; status=$$?; \
	  $(COMPOSE) cp intelligence:/tmp/assistant-eval.md docs/testing/assistant-eval.md; \
	  exit $$status
