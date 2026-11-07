# PBIP developer commands. Requires: docker, uv, pnpm, GNU make, bash.
SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

UV ?= uv
PNPM ?= pnpm
COMPOSE_FILE := infra/compose/docker-compose.yml
ENV_FILE := infra/compose/.env
export PYTHONIOENCODING := utf-8
-include $(ENV_FILE)
COMPOSE := docker compose -f $(COMPOSE_FILE) --env-file $(ENV_FILE)
PY_PACKAGES := -p pbip_common -p pbip_features -p pbip_generator -p payments_core -p bff -p risk_engine -p intelligence -p fraud -p segmentation -p recommendations

.PHONY: help env up up-infra up-all down logs ps lint fmt typecheck test test-live test-cov seed \
        gen-data gen-data-small fixtures clean eval-reco train-segments train-fraud ac-report index-kb eval-assistant \n        gen-client e2e lighthouse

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
	$(UV) run pbip-seed --data data/out --reset
	$(UV) run pbip-risk-seed --data data/out
	$(MAKE) train-fraud
	$(UV) run pbip-intel-seed --data data/out --reset
	$(MAKE) index-kb
	cd ml && $(UV) run python -m fraud.backfill --data ../data/out --model-version latest 	  --dsn postgresql://$(or $(POSTGRES_USER),pbip_admin):$(or $(POSTGRES_PASSWORD),change-me-admin)@localhost:$(or $(POSTGRES_HOST_PORT),5432)/pbip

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
