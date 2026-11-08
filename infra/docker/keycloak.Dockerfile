# syntax=docker/dockerfile:1.7
# Keycloak for Render: the realm is baked in and the server is pre-built (`kc.sh build`), so it
# starts in seconds instead of re-augmenting on every boot. Build context: the repository root.
FROM quay.io/keycloak/keycloak:26.0.7 AS builder
ENV KC_DB=postgres \
    KC_HEALTH_ENABLED=true \
    KC_METRICS_ENABLED=true
RUN /opt/keycloak/bin/kc.sh build

FROM quay.io/keycloak/keycloak:26.0.7
COPY --from=builder /opt/keycloak/ /opt/keycloak/
# The realm uses ${AURORA_BFF_CLIENT_SECRET}, ${PBIP_WORKERS_CLIENT_SECRET} and ${PUBLIC_BASE_URL}
# placeholders that Keycloak substitutes from the environment on import.
COPY infra/keycloak/aurora-realm.json /opt/keycloak/data/import/aurora-realm.json
COPY infra/keycloak/theme /opt/keycloak/themes/aurora
COPY --chmod=0755 infra/render/keycloak-entrypoint.sh /opt/keycloak/render-entrypoint.sh
ENV KC_DB=postgres \
    KC_HEALTH_ENABLED=true \
    KC_METRICS_ENABLED=true \
    KC_HOSTNAME_BACKCHANNEL_DYNAMIC=true
EXPOSE 10000
ENTRYPOINT ["/opt/keycloak/render-entrypoint.sh"]
