#!/usr/bin/env bash
# Generates a local CA + server certificate (HTTPS without internet).
# Install nginx/certs/ca.crt on client machines to trust the certificate.
set -euo pipefail

CERT_DIR="$(cd "$(dirname "$0")/.." && pwd)/nginx/certs"
mkdir -p "$CERT_DIR"
cd "$CERT_DIR"

if [ -f fullchain.pem ] && [ -f privkey.pem ]; then
  echo "Certificates already exist in $CERT_DIR"
  exit 0
fi

DOMAIN="${DOMAIN:-vexel-soft.dz}"
SERVER_IP="${SERVER_IP:-10.10.10.50}"

# 1. Local CA
openssl genrsa -out ca.key 4096
openssl req -x509 -new -nodes -key ca.key -sha256 -days 3650 -out ca.crt \
  -subj "/C=DZ/O=Vexel Soft/CN=Vexel Soft Local CA"

# 2. Server key + certificate signed by the CA
openssl genrsa -out privkey.pem 2048
openssl req -new -key privkey.pem -out server.csr \
  -subj "/C=DZ/O=Vexel Soft/CN=${DOMAIN}"

cat > san.cnf <<EOF
subjectAltName = DNS:${DOMAIN}, DNS:*.${DOMAIN}, DNS:mail.${DOMAIN}, DNS:netdata.${DOMAIN}, DNS:pointage.${DOMAIN}, IP:${SERVER_IP}, IP:127.0.0.1
EOF

openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out fullchain.pem -days 3650 -sha256 -extfile san.cnf

rm -f server.csr san.cnf ca.srl
echo "Done. Certificates in $CERT_DIR"
echo "Copy ca.crt to client machines and install it as a trusted root certificate."
