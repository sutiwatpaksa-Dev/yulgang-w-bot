#!/usr/bin/env bash
# One-time setup of the Linux side (WSL2 Ubuntu 24.04) that runs the bot, because Windows
# Smart App Control blocks unsigned numpy/opencv DLLs on the host (decision D22).
# Run as root:  wsl -d Ubuntu-24.04 -u root -- bash scripts/wsl_setup.sh
set -euo pipefail

# WSL2's NAT drops large TLS packets on some networks -> HTTPS (pip) hangs; lower the MTU.
ip link set dev eth0 mtu 1400 || true
cat > /etc/wsl.conf <<'EOF'
[boot]
systemd=true
command="ip link set dev eth0 mtu 1400"
EOF

python3 -m venv /opt/ygvenv
/opt/ygvenv/bin/pip install -q numpy opencv-python-headless pyyaml pytest
echo "venv ready: /opt/ygvenv/bin/python"
