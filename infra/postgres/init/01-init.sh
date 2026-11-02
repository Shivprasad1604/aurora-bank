#!/usr/bin/env bash
# Creates roles, the Keycloak database and per-service schemas on first start.
# pbip_migrator owns schemas (runs Alembic); pbip_app is the runtime role. Grants that
# remove UPDATE/DELETE on insert-only tables are applied by the migrations themselves.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
CREATE ROLE pbip_migrator LOGIN PASSWORD '${PBIP_MIGRATOR_PASSWORD}';
CREATE ROLE pbip_app LOGIN PASSWORD '${PBIP_APP_PASSWORD}';
CREATE ROLE keycloak LOGIN PASSWORD '${KEYCLOAK_DB_PASSWORD}';
CREATE DATABASE keycloak OWNER keycloak;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO pbip_app, pbip_migrator;
GRANT CREATE ON DATABASE ${POSTGRES_DB} TO pbip_migrator;
SQL

for schema in payments fraud_ops audit network risk intel assistant; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
CREATE SCHEMA IF NOT EXISTS ${schema} AUTHORIZATION pbip_migrator;
GRANT USAGE ON SCHEMA ${schema} TO pbip_app;
ALTER DEFAULT PRIVILEGES FOR ROLE pbip_migrator IN SCHEMA ${schema}
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pbip_app;
ALTER DEFAULT PRIVILEGES FOR ROLE pbip_migrator IN SCHEMA ${schema}
  GRANT USAGE, SELECT ON SEQUENCES TO pbip_app;
SQL
done
