#!/bin/bash

# Minimal SSH Reverse Tunnel Script for DGX Proxy Access
# Run this on laptop to enable DGX internet access via Tinyproxy

set -e

PROXY_PORT="8888"

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }

# Check if environment variables are set
if [[ -z "$DGX_HOST" || -z "$DGX_USER" || -z "$DGX_PORT" ]]; then
    log_error "Required environment variables not set:"
    echo "  export DGX_HOST=\"10.246.80.14\""
    echo "  export DGX_USER=\"naren\""
    echo "  export DGX_PORT=\"6030\""
    exit 1
fi

# Kill existing tunnel
log_info "Stopping any existing SSH tunnel..."
pkill -f "ssh.*-R ${PROXY_PORT}:localhost:${PROXY_PORT}.*${DGX_USER}@${DGX_HOST}" 2>/dev/null || true

# Check if Tinyproxy is running
if ! ss -lntp | grep -q ":${PROXY_PORT}"; then
    log_error "Tinyproxy is not running on port ${PROXY_PORT}"
    echo "Start it with: sudo systemctl start tinyproxy"
    exit 1
fi

# Create SSH reverse tunnel
log_info "Creating SSH reverse tunnel to ${DGX_USER}@${DGX_HOST}:${DGX_PORT}..."
ssh -p ${DGX_PORT} -R ${PROXY_PORT}:localhost:${PROXY_PORT} ${DGX_USER}@${DGX_HOST} -N -f

# Verify tunnel is established
sleep 2
if pgrep -f "ssh.*-R ${PROXY_PORT}:localhost:${PROXY_PORT}.*${DGX_USER}@${DGX_HOST}" > /dev/null; then
    log_success "SSH reverse tunnel established (PID: $(pgrep -f "ssh.*-R ${PROXY_PORT}:localhost:${PROXY_PORT}.*${DGX_USER}@${DGX_HOST}"))"
else
    log_error "Failed to establish SSH tunnel"
    exit 1
fi

# Test DGX connectivity via tunnel
log_info "Testing DGX proxy connectivity..."
if ssh -p ${DGX_PORT} ${DGX_USER}@${DGX_HOST} "timeout 10 curl -s -x http://localhost:${PROXY_PORT} -I https://example.com" | grep -q "200 Connection established"; then
    log_success "DGX can access internet via proxy tunnel"
else
    log_error "DGX proxy connectivity test failed"
    echo "The tunnel is established but DGX cannot reach the internet through it."
    echo "Check Tinyproxy configuration and try again."
    exit 1
fi

echo
log_success "Tunnel is ready! DGX can now access internet via laptop proxy."
echo
echo "On DGX, set these environment variables:"
echo "  export http_proxy=\"http://localhost:${PROXY_PORT}\""
echo "  export https_proxy=\"\$http_proxy\""
echo
echo "To stop the tunnel:"
echo "  pkill -f \"ssh.*-R ${PROXY_PORT}:localhost:${PROXY_PORT}.*${DGX_USER}@${DGX_HOST}\""
