"""Zeno Connect: secure LAN phone companion gateway (WebSocket).

Clean-room implementation from the Connect protocol spec: Zeno's existing
single-use QR pairing model + server-side capability policy + Brain approval
tiers, carrying a Brahma-Connect-shaped command catalog.
"""
from .pairing import PairingManager
from .policy import COMMANDS, authorize, missing_params
from .registry import DeviceRegistry
from .server import ConnectGateway

__all__ = [
    "ConnectGateway",
    "DeviceRegistry",
    "PairingManager",
    "COMMANDS",
    "authorize",
    "missing_params",
]
