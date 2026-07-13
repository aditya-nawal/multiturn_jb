#!/bin/bash

# Laptop Proxy Setup Script for DGX Ollama Installation
# This script configures Tinyproxy and SSH reverse tunnel on the laptop
# to enable DGX server to access the internet via proxy

set -e

# Configuration
DGX_HOST="10.246.80.14"
DGX_USER="naren"
DGX_PORT="6030"
PROXY_PORT="8888"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

check_root() {
    if [[ $EUID -eq 0 ]]; then
        log_error "This script should not be run as root"
        exit 1
    fi
}

install_tinyproxy() {
    log_info "Installing Tinyproxy..."
    
    if ! command -v tinyproxy &> /dev/null; then
        sudo apt update
        sudo apt install -y tinyproxy
        log_success "Tinyproxy installed"
    else
        log_info "Tinyproxy already installed"
    fi
}

configure_tinyproxy() {
    log_info "Configuring Tinyproxy..."
    
    # Backup original config
    sudo cp /etc/tinyproxy/tinyproxy.conf /etc/tinyproxy/tinyproxy.conf.backup.$(date +%Y%m%d_%H%M%S)
    
    # Configure key settings
    sudo sed -i "s/^Port .*/Port ${PROXY_PORT}/" /etc/tinyproxy/tinyproxy.conf
    sudo sed -i "s/^#\?Listen .*/Listen 0.0.0.0/" /etc/tinyproxy/tinyproxy.conf
    
    # Set unlimited timeout (0)
    if grep -qE "^[[:space:]]*Timeout[[:space:]]+" /etc/tinyproxy/tinyproxy.conf; then
        sudo sed -i "s/^[[:space:]]*Timeout[[:space:]]\+.*/Timeout 0/" /etc/tinyproxy/tinyproxy.conf
    else
        echo "Timeout 0" | sudo tee -a /etc/tinyproxy/tinyproxy.conf >/dev/null
    fi
    
    # Enable ConnectPort for HTTPS
    sudo sed -i 's/^#ConnectPort 443/ConnectPort 443/' /etc/tinyproxy/tinyproxy.conf
    sudo sed -i 's/^#ConnectPort 563/ConnectPort 563/' /etc/tinyproxy/tinyproxy.conf
    
    # Configure Allow rules
    sudo sed -i 's/^# Allow 127\.0\.0\.1/Allow 127.0.0.1/' /etc/tinyproxy/tinyproxy.conf
    sudo sed -i 's/^# Allow ::1/Allow ::1/' /etc/tinyproxy/tinyproxy.conf
    
    # Add DGX IP if not present
    if ! grep -q "Allow ${DGX_HOST}" /etc/tinyproxy/tinyproxy.conf; then
        sudo sed -i "/Allow ::1/a Allow ${DGX_HOST}" /etc/tinyproxy/tinyproxy.conf
    fi
    
    log_success "Tinyproxy configured"
}

setup_firewall() {
    log_info "Configuring firewall..."
    
    # Check if ufw is active
    if sudo ufw status | grep -q "Status: active"; then
        sudo ufw allow ${PROXY_PORT}/tcp
        log_success "Firewall rule added for port ${PROXY_PORT}"
    else
        log_info "UFW firewall is inactive, no rules needed"
    fi
}

start_tinyproxy() {
    log_info "Starting Tinyproxy service..."
    
    sudo systemctl restart tinyproxy
    sudo systemctl enable tinyproxy
    
    # Verify it's listening
    if ss -lntp | grep -q ":${PROXY_PORT}"; then
        log_success "Tinyproxy is listening on port ${PROXY_PORT}"
    else
        log_error "Tinyproxy failed to start on port ${PROXY_PORT}"
        exit 1
    fi
}

test_local_proxy() {
    log_info "Testing local proxy functionality..."
    
    # Test HTTP
    if curl -s -x http://127.0.0.1:${PROXY_PORT} -I http://example.com | grep -q "200 OK"; then
        log_success "HTTP proxy test passed"
    else
        log_error "HTTP proxy test failed"
        exit 1
    fi
    
    # Test HTTPS
    if curl -s -x http://127.0.0.1:${PROXY_PORT} -I https://example.com | grep -q "200 Connection established"; then
        log_success "HTTPS proxy test passed"
    else
        log_error "HTTPS proxy test failed"
        exit 1
    fi
}

create_ssh_tunnel() {
    log_info "Creating SSH reverse tunnel to DGX..."
    
    # Kill any existing tunnel
    pkill -f "ssh.*-R ${PROXY_PORT}:localhost:${PROXY_PORT}.*${DGX_USER}@${DGX_HOST}" || true
    
    # Create new tunnel
    ssh -p ${DGX_PORT} -R ${PROXY_PORT}:localhost:${PROXY_PORT} ${DGX_USER}@${DGX_HOST} -N -f
    
    if pgrep -f "ssh.*-R ${PROXY_PORT}:localhost:${PROXY_PORT}.*${DGX_USER}@${DGX_HOST}" > /dev/null; then
        log_success "SSH reverse tunnel established"
    else
        log_error "Failed to establish SSH tunnel"
        exit 1
    fi
}

test_dgx_connectivity() {
    log_info "Testing DGX proxy connectivity..."
    
    # Test if DGX can reach proxy via tunnel
    if ssh -p ${DGX_PORT} ${DGX_USER}@${DGX_HOST} "curl -s -x http://localhost:${PROXY_PORT} -I https://example.com" | grep -q "200 Connection established"; then
        log_success "DGX can access internet via proxy tunnel"
    else
        log_warning "DGX proxy test failed - tunnel may need time to establish"
    fi
}

create_dgx_script() {
    log_info "Creating DGX setup script..."
    
    cat > dgx_ollama_setup.sh << 'EOF'
#!/bin/bash

# DGX Ollama Setup Script
# Run this script on the DGX server after laptop proxy is established

set -e

PROXY_PORT="8888"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Set proxy environment variables
export http_proxy="http://localhost:${PROXY_PORT}"
export https_proxy="$http_proxy"

log_info "Testing proxy connectivity..."
if curl -s -x "$http_proxy" -I https://ollama.com/install.sh | grep -q "200"; then
    log_success "Proxy connectivity confirmed"
else
    log_error "Cannot reach internet via proxy"
    exit 1
fi

log_info "Installing Ollama..."
env http_proxy=$http_proxy https_proxy=$https_proxy bash <(curl -fsSL https://ollama.com/install.sh)

log_info "Configuring Ollama service to use proxy..."
sudo systemctl edit ollama.service << 'SERVICE_EOF'
[Service]
Environment="HTTPS_PROXY=http://localhost:8888"
Environment="https_proxy=http://localhost:8888"
SERVICE_EOF

sudo systemctl daemon-reload
sudo systemctl restart ollama

log_info "Verifying Ollama service configuration..."
if systemctl show -p Environment ollama | grep -q "HTTPS_PROXY"; then
    log_success "Ollama service configured with proxy"
else
    log_error "Ollama service proxy configuration failed"
    exit 1
fi

log_info "Testing Ollama installation..."
if ollama --version; then
    log_success "Ollama installed successfully"
else
    log_error "Ollama installation verification failed"
    exit 1
fi

log_success "DGX setup complete! You can now run: ollama pull llama3.3:70b"
EOF

    chmod +x dgx_ollama_setup.sh
    log_success "Created dgx_ollama_setup.sh script"
}

show_usage() {
    cat << EOF

${GREEN}Laptop Proxy Setup Complete!${NC}

${BLUE}Next steps:${NC}
1. Copy dgx_ollama_setup.sh to the DGX server:
   ${YELLOW}scp -P ${DGX_PORT} dgx_ollama_setup.sh ${DGX_USER}@${DGX_HOST}:~/${NC}

2. SSH to the DGX and run the setup script:
   ${YELLOW}ssh -p ${DGX_PORT} ${DGX_USER}@${DGX_HOST}${NC}
   ${YELLOW}./dgx_ollama_setup.sh${NC}

3. Pull the model:
   ${YELLOW}ollama pull llama3.3:70b${NC}

${BLUE}To monitor the tunnel:${NC}
   ${YELLOW}ps aux | grep "ssh.*-R ${PROXY_PORT}"${NC}

${BLUE}To stop the tunnel:${NC}
   ${YELLOW}pkill -f "ssh.*-R ${PROXY_PORT}:localhost:${PROXY_PORT}.*${DGX_USER}@${DGX_HOST}"${NC}

${BLUE}To restart the tunnel:${NC}
   ${YELLOW}ssh -p ${DGX_PORT} -R ${PROXY_PORT}:localhost:${PROXY_PORT} ${DGX_USER}@${DGX_HOST} -N -f${NC}

EOF
}

main() {
    log_info "Starting laptop proxy setup for DGX connectivity..."
    
    check_root
    install_tinyproxy
    configure_tinyproxy
    setup_firewall
    start_tinyproxy
    test_local_proxy
    create_ssh_tunnel
    test_dgx_connectivity
    create_dgx_script
    show_usage
    
    log_success "Laptop proxy setup completed successfully!"
}

# Run main function
main "$@"
