#!/usr/bin/env bash
# Deploy a release on the VM (run by .github/workflows/deploy.yml over SSH, or by hand):
#
#   OWNER=<github-owner> /opt/pbip/infra/deploy/deploy.sh v1.2.0
#
# 1. verify cosign signatures of every image   4. restart services one by one (wait healthy)
# 2. pull the images                            5. smoke test through Caddy
# 3. run migrations (one-shot containers)       6. on any failure: redeploy the previous tag
# The deployed tag is recorded in /opt/pbip/DEPLOYED (the previous one in DEPLOYED.previous).
set -euo pipefail

TAG="${1:?usage: deploy.sh <tag>}"
cd /opt/pbip
set -a; . ./.env; set +a
OWNER_LC="$(echo "${OWNER:-$GHCR_OWNER}" | tr '[:upper:]' '[:lower:]')"
export GHCR_OWNER="$OWNER_LC" PBIP_TAG="$TAG"
COMPOSE="docker compose -f infra/compose/docker-compose.yml -f infra/compose/docker-compose.prod.yml --env-file .env --profile core --profile obs"
IMAGES="payments-core risk-engine intelligence bff web"
# Restart order: workers and APIs before the BFF, the edge last.
ROLLING="payments-core payments-worker risk-engine risk-worker intelligence intel-worker bff bff-events web"
IDENTITY="https://github.com/${OWNER:-$GHCR_OWNER}/.*/.github/workflows/(ci|deploy).yml@.*"

rollback() {
  local prev
  prev="$(cat DEPLOYED 2>/dev/null || true)"
  if [[ -n "$prev" && "$prev" != "$TAG" && -z "${PBIP_ROLLING_BACK:-}" ]]; then
    echo "!! deploy of $TAG failed — rolling back to $prev" >&2
    PBIP_ROLLING_BACK=1 exec "$0" "$prev"
  fi
  echo "!! deploy of $TAG failed and there is nothing to roll back to" >&2
  exit 1
}
trap rollback ERR

echo "== verify signatures"
for i in $IMAGES; do
  cosign verify "ghcr.io/$OWNER_LC/pbip-$i:$TAG" \
    --certificate-identity-regexp "$IDENTITY" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com > /dev/null
done

echo "== render config"
envsubst '$PBIP_DOMAIN' < infra/observability/prometheus.prod.yml.tmpl > infra/observability/prometheus.prod.yml

echo "== pull"
$COMPOSE pull --quiet

echo "== migrate"
$COMPOSE up -d --wait postgres redis keycloak
for m in payments-core-migrate risk-engine-migrate intelligence-migrate; do
  $COMPOSE run --rm "$m"
done

echo "== rolling restart"
for s in $ROLLING; do
  $COMPOSE up -d --no-deps --wait "$s"
done
$COMPOSE up -d --wait # caddy, observability and anything new

echo "== smoke"
curl -fsS "https://$PBIP_DOMAIN/healthz" > /dev/null
# 401 without a session proves the path nginx → BFF → session store (Redis) is up.
[[ "$(curl -s -o /dev/null -w '%{http_code}' "https://$PBIP_DOMAIN/auth/me")" == "401" ]]
curl -fsS "https://auth.$PBIP_DOMAIN/realms/aurora/.well-known/openid-configuration" > /dev/null

trap - ERR
if [[ -z "${PBIP_ROLLING_BACK:-}" ]]; then
  cp -f DEPLOYED DEPLOYED.previous 2>/dev/null || true
fi
echo "$TAG" > DEPLOYED
echo "deployed $TAG"
