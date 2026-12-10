#!/usr/bin/env sh
# Generate a self-signed certificate for running the Finance API over HTTPS
# locally. Browsers will warn about it — that's expected for a dev cert.
# Production: terminate TLS at a proxy / load balancer / Cloud Run instead.
#
#   ./scripts/make_dev_cert.sh            # writes certs/dev-cert.pem and certs/dev-key.pem
#   SSL_CERTFILE=certs/dev-cert.pem SSL_KEYFILE=certs/dev-key.pem python -m finance_api
set -eu
OUT_DIR="${1:-certs}"
mkdir -p "$OUT_DIR"
openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
  -keyout "$OUT_DIR/dev-key.pem" -out "$OUT_DIR/dev-cert.pem" \
  -subj "/CN=localhost" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"
chmod 600 "$OUT_DIR/dev-key.pem"
echo "Wrote $OUT_DIR/dev-cert.pem and $OUT_DIR/dev-key.pem (valid 30 days)"
