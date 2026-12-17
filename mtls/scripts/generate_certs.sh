#!/usr/bin/env bash
# mtls/scripts/generate_certs.sh
# Generate mTLS certificates for TRex components
# Usage: ./generate_certs.sh [ca_days] [cert_days] [output_dir]

set -euo pipefail

CA_DAYS=${1:-3650}          # 10 years for CA
CERT_DAYS=${2:-365}         # 1 year for leaf certs
OUTPUT_DIR=${3:-../certs}

mkdir -p "${OUTPUT_DIR}"

echo "=== Generating mTLS Certificates ==="
echo "CA validity: ${CA_DAYS} days"
echo "Cert validity: ${CERT_DAYS} days"
echo "Output: ${OUTPUT_DIR}"
echo ""

# Generate CA
echo "[1/6] Generating CA key and certificate..."
openssl genrsa -out "${OUTPUT_DIR}/ca.key" 4096
openssl req -x509 -new -nodes -key "${OUTPUT_DIR}/ca.key" \
    -sha256 -days "${CA_DAYS}" \
    -out "${OUTPUT_DIR}/ca.crt" \
    -subj "/CN=TRex-CA/O=TRex Traffic Generator"

# Generate server cert for REST API
echo "[2/6] Generating REST API server certificate..."
openssl genrsa -out "${OUTPUT_DIR}/api-server.key" 2048
openssl req -new -key "${OUTPUT_DIR}/api-server.key" \
    -out "${OUTPUT_DIR}/api-server.csr" \
    -subj "/CN=trex-api-server/O=TRex Traffic Generator"
openssl x509 -req -in "${OUTPUT_DIR}/api-server.csr" \
    -CA "${OUTPUT_DIR}/ca.crt" -CAkey "${OUTPUT_DIR}/ca.key" -CAcreateserial \
    -out "${OUTPUT_DIR}/api-server.crt" \
    -days "${CERT_DAYS}" -sha256 \
    -extfile <(cat <<EOF
[req]
distinguished_name = req_distinguished_name
req_extensions = v3_req
[req_distinguished_name]
[v3_req]
subjectAltName = @alt_names
keyUsage = keyEncipherment, dataEncipherment
extendedKeyUsage = serverAuth
[alt_names]
DNS.1 = trex-api
DNS.2 = trex-api.trex-system.svc.cluster.local
DNS.3 = localhost
IP.1 = 127.0.0.1
EOF
)

# Generate client cert for Dashboard
echo "[3/6] Generating Dashboard client certificate..."
openssl genrsa -out "${OUTPUT_DIR}/dashboard-client.key" 2048
openssl req -new -key "${OUTPUT_DIR}/dashboard-client.key" \
    -out "${OUTPUT_DIR}/dashboard-client.csr" \
    -subj "/CN=trex-dashboard/O=TRex Traffic Generator"
openssl x509 -req -in "${OUTPUT_DIR}/dashboard-client.csr" \
    -CA "${OUTPUT_DIR}/ca.crt" -CAkey "${OUTPUT_DIR}/ca.key" -CAcreateserial \
    -out "${OUTPUT_DIR}/dashboard-client.crt" \
    -days "${CERT_DAYS}" -sha256 \
    -extfile <(cat <<EOF
[req]
req_extensions = v3_req
[v3_req]
keyUsage = keyEncipherment, dataEncipherment
extendedKeyUsage = clientAuth
EOF
)

# Generate client cert for Operator
echo "[4/6] Generating Operator client certificate..."
openssl genrsa -out "${OUTPUT_DIR}/operator-client.key" 2048
openssl req -new -key "${OUTPUT_DIR}/operator-client.key" \
    -out "${OUTPUT_DIR}/operator-client.csr" \
    -subj "/CN=trex-operator/O=TRex Traffic Generator"
openssl x509 -req -in "${OUTPUT_DIR}/operator-client.csr" \
    -CA "${OUTPUT_DIR}/ca.crt" -CAkey "${OUTPUT_DIR}/ca.key" -CAcreateserial \
    -out "${OUTPUT_DIR}/operator-client.crt" \
    -days "${CERT_DAYS}" -sha256 \
    -extfile <(cat <<EOF
[req]
req_extensions = v3_req
[v3_req]
keyUsage = keyEncipherment, dataEncipherment
extendedKeyUsage = clientAuth
EOF
)

# Generate server cert for Exporter
echo "[5/6] Generating Exporter server certificate..."
openssl genrsa -out "${OUTPUT_DIR}/exporter-server.key" 2048
openssl req -new -key "${OUTPUT_DIR}/exporter-server.key" \
    -out "${OUTPUT_DIR}/exporter-server.csr" \
    -subj "/CN=trex-exporter/O=TRex Traffic Generator"
openssl x509 -req -in "${OUTPUT_DIR}/exporter-server.csr" \
    -CA "${OUTPUT_DIR}/ca.crt" -CAkey "${OUTPUT_DIR}/ca.key" -CAcreateserial \
    -out "${OUTPUT_DIR}/exporter-server.crt" \
    -days "${CERT_DAYS}" -sha256 \
    -extfile <(cat <<EOF
[req]
req_extensions = v3_req
[v3_req]
subjectAltName = @alt_names
keyUsage = keyEncipherment, dataEncipherment
extendedKeyUsage = serverAuth
[alt_names]
DNS.1 = trex-exporter
DNS.2 = trex-exporter.trex-system.svc.cluster.local
DNS.3 = localhost
IP.1 = 127.0.0.1
EOF
)

# Generate client cert for Prometheus
echo "[6/6] Generating Prometheus client certificate..."
openssl genrsa -out "${OUTPUT_DIR}/prometheus-client.key" 2048
openssl req -new -key "${OUTPUT_DIR}/prometheus-client.key" \
    -out "${OUTPUT_DIR}/prometheus-client.csr" \
    -subj "/CN=prometheus/O=TRex Traffic Generator"
openssl x509 -req -in "${OUTPUT_DIR}/prometheus-client.csr" \
    -CA "${OUTPUT_DIR}/ca.crt" -CAkey "${OUTPUT_DIR}/ca.key" -CAcreateserial \
    -out "${OUTPUT_DIR}/prometheus-client.crt" \
    -days "${CERT_DAYS}" -sha256 \
    -extfile <(cat <<EOF
[req]
req_extensions = v3_req
[v3_req]
keyUsage = keyEncipherment, dataEncipherment
extendedKeyUsage = clientAuth
EOF
)

echo ""
echo "=== Certificate Generation Complete ==="
echo ""
echo "Files generated in ${OUTPUT_DIR}:"
ls -la "${OUTPUT_DIR}/"
echo ""
echo "Important files:"
echo "  CA:              ${OUTPUT_DIR}/ca.crt (distribute to all clients)"
echo "  API Server:      ${OUTPUT_DIR}/api-server.crt + api-server.key"
echo "  Dashboard:       ${OUTPUT_DIR}/dashboard-client.crt + dashboard-client.key"
echo "  Operator:        ${OUTPUT_DIR}/operator-client.crt + operator-client.key"
echo "  Exporter:        ${OUTPUT_DIR}/exporter-server.crt + exporter-server.key"
echo "  Prometheus:      ${OUTPUT_DIR}/prometheus-client.crt + prometheus-client.key"
echo ""
echo "To create Kubernetes secrets:"
echo "  kubectl create secret generic trex-mtls-ca --from-file=ca.crt=${OUTPUT_DIR}/ca.crt -n trex-system"
echo "  kubectl create secret tls trex-api-tls --cert=${OUTPUT_DIR}/api-server.crt --key=${OUTPUT_DIR}/api-server.key -n trex-system"
echo "  kubectl create secret tls trex-exporter-tls --cert=${OUTPUT_DIR}/exporter-server.crt --key=${OUTPUT_DIR}/exporter-server.key -n trex-system"