"""Client address resolution behind trusted proxies.

``X-Forwarded-For`` is attacker-controlled unless the request actually came from
a proxy we operate. Only peers inside ``TRUSTED_PROXIES`` may contribute a
forwarded address, and the chain is walked from the right so a client cannot
spoof its address by prepending entries of its own.

With no trusted proxies configured the header is ignored completely and the
socket peer address is authoritative.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Sequence

from starlette.requests import Request

#: Cap on how many ``X-Forwarded-For`` hops are inspected.
_MAX_HOPS = 16


def _networks(cidrs: Iterable[str]) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for raw in cidrs:
        value = raw.strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            # A malformed entry must never make us trust an arbitrary address.
            continue
    return networks


def _is_trusted(
    address: str,
    networks: Sequence[ipaddress.IPv4Network | ipaddress.IPv6Network],
) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(parsed in network for network in networks)


def forwarded_chain(request: Request) -> list[str]:
    raw = request.headers.get("x-forwarded-for") or ""
    return [part.strip() for part in raw.split(",") if part.strip()][:_MAX_HOPS]


def client_ip(request: Request, trusted_proxies: Iterable[str] = ()) -> str | None:
    """Return the caller's address, honouring only trusted proxy hops."""
    peer = request.client.host if request.client is not None else None
    if peer is None:
        return None

    networks = _networks(trusted_proxies)
    if not networks or not _is_trusted(peer, networks):
        return peer

    # Walk right-to-left: the first untrusted hop is the real client.
    hops = forwarded_chain(request)
    for hop in reversed(hops):
        if not _is_trusted(hop, networks):
            try:
                return str(ipaddress.ip_address(hop))
            except ValueError:
                # Garbage in the trusted chain: fall back to the socket peer.
                return peer
    return peer


def rate_limit_identity(request: Request, trusted_proxies: Iterable[str] = ()) -> str:
    """Stable rate-limit bucket for a request.

    Prefers the authenticated subject when a bearer token is present so one
    abusive account cannot exhaust a shared NAT address; otherwise the resolved
    client address is used.
    """
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        token = header.split(" ", 1)[1].strip()
        if token:
            # Short digest: never store or log the credential itself.
            import hashlib

            return "sub:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
    return "ip:" + (client_ip(request, trusted_proxies) or "unknown")


__all__ = ["client_ip", "forwarded_chain", "rate_limit_identity"]
