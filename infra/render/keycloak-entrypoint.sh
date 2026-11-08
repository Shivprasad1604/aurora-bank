#!/bin/sh
# Keycloak on Render: derive its database settings from the Render Postgres owner URL, then start.
#
#   ADMIN_DATABASE_URL    postgresql://owner:pw@host[:port]/database   (fromDatabase connectionString)
#   KEYCLOAK_DB_PASSWORD  password of the `keycloak` role (created by infra/render/bootstrap_db.py)
#   PBIP_AUTH_URL         this service's public https URL; also the OIDC issuer host
#   PBIP_APP_URL          the Vercel URL of the app (redirect URIs after sign-in and sign-out)
#
# Keycloak shares the application database but lives in its own schema owned by its own role.
# Until bootstrap_db.py has run (it runs as a backend's pre-deploy command), the login fails and
# Render restarts the container; once the role exists it starts normally.
set -eu

: "${ADMIN_DATABASE_URL:?ADMIN_DATABASE_URL is not set}"
: "${KEYCLOAK_DB_PASSWORD:?KEYCLOAK_DB_PASSWORD is not set}"
: "${PBIP_AUTH_URL:?PBIP_AUTH_URL is not set (the public https URL of this service)}"
: "${PBIP_APP_URL:?PBIP_APP_URL is not set (the Vercel URL of the app)}"

case "${PBIP_AUTH_URL}${PBIP_APP_URL}" in
  *REPLACE-ME*)
    echo "PBIP_AUTH_URL / PBIP_APP_URL still hold the REPLACE-ME placeholders: edit the"          "aurora-urls environment group in the Render dashboard, then redeploy." >&2
    exit 64 ;;
esac

# The realm import substitutes this into the client's redirect and post-logout URIs.
export PUBLIC_BASE_URL="${PBIP_APP_URL}"

rest="${ADMIN_DATABASE_URL#*://}"      # user:pw@host[:port]/database[?params]
rest="${rest#*@}"                      # host[:port]/database[?params]
hostport="${rest%%/*}"
database="${rest#*/}"
database="${database%%\?*}"

export KC_DB_URL="jdbc:postgresql://${hostport}/${database}"
export KC_DB_SCHEMA="keycloak"
export KC_DB_USERNAME="keycloak"
export KC_DB_PASSWORD="${KEYCLOAK_DB_PASSWORD}"
# Render's Postgres allows ~100 connections in total; keep Keycloak's pool small.
export KC_DB_POOL_MAX_SIZE="${KC_DB_POOL_MAX_SIZE:-8}"
export KC_DB_POOL_INITIAL_SIZE="${KC_DB_POOL_INITIAL_SIZE:-2}"

exec /opt/keycloak/bin/kc.sh start --optimized --import-realm \
  --http-enabled=true --http-port="${PORT:-10000}" \
  --proxy-headers=xforwarded --hostname="${PBIP_AUTH_URL}"
