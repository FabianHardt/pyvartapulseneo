"""Async, read-only client for the VARTA pulse neo home battery (Modbus TCP and web API)."""

from .exceptions import VartaAuthError, VartaConnectionError, VartaError
from .modbus import ModbusClient, ModbusData, State, decode
from .web import DeviceError, WebClient, WebData

__all__ = [
    "DeviceError",
    "ModbusClient",
    "ModbusData",
    "State",
    "VartaAuthError",
    "VartaConnectionError",
    "VartaError",
    "WebClient",
    "WebData",
    "decode",
]
__version__ = "0.1.0"
