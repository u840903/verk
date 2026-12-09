#!/bin/bash
# Limits the container's outbound traffic to an allowlist. Run as root; safe to
# run again (it rebuilds the rules from scratch).
#
# Allowed: DNS, GitHub (its published IP ranges), Anthropic, and the npm and
# PyPI registries. Add domains with VERK_ALLOW_DOMAINS="a.example b.example".
# Domains are resolved once, when this runs; a CDN that changes addresses later
# needs a re-run (container/run attach does that).
set -euo pipefail

DOMAINS=(
  api.anthropic.com claude.ai sentry.io
  registry.npmjs.org pypi.org files.pythonhosted.org
  objects.githubusercontent.com release-assets.githubusercontent.com
  raw.githubusercontent.com codeload.github.com
)
# shellcheck disable=SC2206
DOMAINS+=(${VERK_ALLOW_DOMAINS:-})

iptables -P OUTPUT ACCEPT
iptables -F
iptables -X
ipset destroy verk-allowed 2>/dev/null || true
ipset create verk-allowed hash:net

# GitHub publishes the ranges for its web, API and git endpoints.
meta=$(curl -fsS --max-time 20 https://api.github.com/meta)
for cidr in $(jq -r '(.web + .api + .git)[] | select(contains(":") | not)' <<<"$meta" | sort -u); do
  ipset add verk-allowed "$cidr" -exist
done

for domain in "${DOMAINS[@]}"; do
  ips=$(dig +short A "$domain" | grep -E '^[0-9.]+$' || true)
  if [ -z "$ips" ]; then
    echo "init-firewall: warning: could not resolve $domain; not allowed" >&2
    continue
  fi
  for ip in $ips; do ipset add verk-allowed "$ip" -exist; done
done

iptables -A OUTPUT -o lo -j ACCEPT
iptables -A OUTPUT -p udp --dport 53 -j ACCEPT
iptables -A OUTPUT -p tcp --dport 53 -j ACCEPT
iptables -A OUTPUT -m state --state ESTABLISHED,RELATED -j ACCEPT
iptables -A OUTPUT -m set --match-set verk-allowed dst -j ACCEPT
iptables -A OUTPUT -j REJECT --reject-with icmp-port-unreachable
iptables -P OUTPUT DROP
# No IPv6 rules are kept up to date, so block IPv6 outright.
ip6tables -P OUTPUT DROP 2>/dev/null || true
ip6tables -A OUTPUT -o lo -j ACCEPT 2>/dev/null || true

for site in https://www.google.com https://www.wikipedia.org; do
  if curl -sS --max-time 5 -o /dev/null "$site" 2>/dev/null; then
    echo "init-firewall: $site is reachable; the firewall isn't working" >&2
    exit 1
  fi
done
curl -fsS --max-time 10 https://api.github.com/zen >/dev/null
echo "init-firewall: ok"
