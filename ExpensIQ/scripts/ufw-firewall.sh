#!/usr/bin/env bash
# ExpensIQ — UFW firewall for the Oracle VM.
# Exposes only SSH (22), HTTP (80) and HTTPS (443). All other ports
# (PostgreSQL 5432, Redis 6379, ClamAV 3310, API 8000, worker 8100) stay
# private on the Docker network. Run with sudo.
set -euo pipefail

ufw --force reset
ufw default deny incoming
ufw default allow outgoing

ufw allow 22/tcp    # SSH
ufw allow 80/tcp    # HTTP (Caddy redirect + ACME)
ufw allow 443/tcp   # HTTPS
ufw allow 443/udp   # HTTP/3 (optional)

ufw --force enable
ufw status verbose