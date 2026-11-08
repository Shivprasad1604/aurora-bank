#!/usr/bin/env bash
# Deploy the backend on the VM (ADR 0019): build from source on the VM, migrate, restart one service
# at a time, smoke-test through Caddy, and roll back to the previous commit on any failure.
#
#   cd /opt/pbip && infra/deploy/deploy.sh [git-ref]        default: origin/main
#
# Images are built here because the free VM is arm64. The Vercel app deploys separately (git push,
# or `vercel --prod`); the two are independent as long as /api and /auth keep their contracts.
set -euo pipefail

cd "$(dirname "$0")/../.."
REF="${1:-origin/main}"
ENV_FILE=infra/compose/.env
[[ -f "$ENV_FILE" ]] || { echo "missing $ENV_FILE: run infra/deploy/make-env.sh" >&2; exit 1; }
set -a; . "$ENV_FILE"; set +a
: "${PBIP_DOMAIN:?}" "${PBIP_APP_URL:?}"

COMPOSE="docker compose -f infra/compose/docker-compose.yml -f infra/compose/docker-compose.prod.yml --env-file $ENV_FILE --profile core --profile obs"
# Restart order: workers and APIs before the BFF.
ROLLING="payments-core payments-worker risk-engine risk-worker intelligence intel-worker bff bff-events"
PREVIOUS="$(git rev-parse HEAD)"

rollback() {
  echo "!! deploy of $REF failed; rolling back to $PREVIOUS" >&2
  git checkout -q "$PREVIOUS"
  PBIP_ROLLING_BACK=1 "$0" "$PREVIOUS" || true
  exit 1
}
if [[ -z "${PBIP_ROLLING_BACK:-}" ]]; then trap rollback ERR; fi

echo "== fetch $REF"
git fetch -q origin
git checkout -q "$REF"
NOW="$(git rev-parse --short HEAD)"

echo "== render config"
envsubst '$PBIP_DOMAIN $PBIP_APP_URL' < infra/observability/prometheus.prod.yml.tmpl > infra/observability/prometheus.prod.yml

echo "== build ($NOW)"
$COMPOSE build

echo "== data services and migrations"
$COMPOSE up -d --wait postgres redis keycloak
for m in payments-core-migrate risk-engine-migrate intelligence-migrate; do
  $COMPOSE run --rm "$m"
done

echo "== rolling restart"
for s in $ROLLING; do
  $COMPOSE up -d --no-deps --wait "$s"
done
$COMPOSE up -d --wait # caddy, mailpit, mlflow, observability and anything new

echo "== smoke"
# 401 without a session proves Caddy -> BFF -> Redis; the OIDC document proves Keycloak behind TLS.
[[ "$(curl -s -o /dev/null -w '%{http_code}' "https://api.$PBIP_DOMAIN/auth/me")" == "401" ]]
curl -fsS "https://auth.$PBIP_DOMAIN/realms/aurora/.well-known/openid-configuration" > /dev/null
# And the app on Vercel proxies to this API (skipped until the first Vercel deploy exists).
if curl -fsS -o /dev/null "$PBIP_APP_URL/"; then
  [[ "$(curl -s -o /dev/null -w '%{http_code}' "$PBIP_APP_URL/auth/me")" == "401" ]]
fi

trap - ERR
echo "deployed $NOW (previous $(git rev-parse --short "$PREVIOUS"))"
