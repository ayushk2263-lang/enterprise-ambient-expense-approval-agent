#!/usr/bin/env bash
# ExpensIQ — DuckDNS dynamic DNS update.
#
# Configure:
#   DUCKDNS_TOKEN=<your token>  (in /etc/expensiq/duckdns.env or cron env)
#   DUCKDNS_DOMAIN=expensiq       (subdomain, without .duckdns.org)
#
# Cron (every 5 minutes):
#   */5 * * * * /opt/expensiq/ExpensIQ/scripts/duckdns-update.sh >> /var/log/duckdns.log 2>&1
set -euo pipefail

: "${DUCKDNS_TOKEN:?DUCKDNS_TOKEN is required}"
: "${DUCKDNS_DOMAIN:=expensiq}"

IP="$(curl -fsS https://api.ipify.org || curl -fsS https://ifconfig.me)"
RESULT="$(curl -fsS "https://www.duckdns.org/update?domains=${DUCKDNS_DOMAIN}&token=${DUCKDNS_TOKEN}&ip=${IP}")"
echo "$(date -Is) ip=${IP} result=${RESULT}"
[ "${RESULT}" = "OK" ] || exit 1