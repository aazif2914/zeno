"""LAN discovery for Zeno Connect: address selection + optional mDNS.

Address selection intentionally reuses phone_companion.lan_addresses
(RFC1918-filtered, no internet probe) instead of guessing via a publichost.
mDNS announcement is best-effort: if zeroconf is unavailable the gateway
still works via QR/manual address.
"""
from __future__ import annotations

from ..phone_companion import lan_addresses as _lan


def lan_addresses():
    """Also allow a private overlay interface (e.g. Tailscale)."""
    import socket
    import ipaddress
    addresses = _lan()
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10") and ip not in addresses:
                addresses.append(ip)
    except OSError:
        pass
    return addresses


class _MdnsHandle:
    def __init__(self, zeroconf, info):
        self._zeroconf = zeroconf
        self._info = info

    def close(self):
        try:
            self._zeroconf.unregister_service(self._info)
            self._zeroconf.close()
        except Exception:
            pass


def announce(host: str, port: int, instance: str = "Zeno"):
    """Advertise `_zeno._tcp` via zeroconf if present. Returns handle or None."""
    try:
        from zeroconf import ServiceInfo as Info, Zeroconf
    except Exception:
        return None
    try:
        import socket as _socket
        addr = _socket.inet_aton(host)
        info = Info(
            "_zeno._tcp.local.",
            f"{instance}._zeno._tcp.local.",
            addresses=[addr],
            port=port,
            properties={"product": "zeno", "protocol": "2"},
        )
        zc = Zeroconf()
        zc.register_service(info)
        return _MdnsHandle(zc, info)
    except Exception:
        return None
