# syntax=docker/dockerfile:1.7
# Mailpit for Render: the demo mailbox that receives OTP and alert emails (nothing leaves the
# platform). The web UI is the service's one public HTTP port, behind basic auth; SMTP is only
# reachable on Render's private network (other services send to <host>:1025).
FROM axllent/mailpit:v1.21
ENV MP_UI_BIND_ADDR=0.0.0.0:10000 \
    MP_SMTP_BIND_ADDR=0.0.0.0:1025 \
    MP_MAX_MESSAGES=500
# MP_UI_AUTH (user:password) is supplied by render.yaml as a generated secret.
EXPOSE 10000 1025
