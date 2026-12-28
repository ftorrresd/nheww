"""Where a flood may go: a private address of this computer's own networks, and nowhere else."""

from __future__ import annotations

import ipaddress
import socket
import ssl

NAME = "casa.internal"  # Caddy makes a certificate of its own for it, without asking anyone


class NotHere(SystemExit):
    """The address is not one of this computer's own networks."""


def private(address: str) -> str:
    """The same address, when it is a literal one that nobody on the internet has. A name is refused
    too: what it leads to can change between looking and connecting."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        raise NotHere(f"Refused: {address!r} is a name, not a private address.") from None
    own = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "fc00::/7", "::1/128")
    if not any(ip in ipaddress.ip_network(network) for network in own):
        raise NotHere(f"Refused: {address} is not a private address.")
    return address


def tls(*protocols: str) -> ssl.SSLContext:
    """Caddy's own certificate is not checked: the address was, and nothing secret is sent."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    context.set_alpn_protocols(list(protocols or ("http/1.1",)))
    return context


def connected(address: str, port: int = 443, source: str = "", seconds: float = 10) -> socket.socket:
    where = (private(address), port)
    return socket.create_connection(where, seconds, (source, 0) if source else None)
