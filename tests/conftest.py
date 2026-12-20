from __future__ import annotations

import json
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"

# Registers 1000..1091 of a real pulse neo (SoC 0 %, standby); the serial number is replaced.
# fmt: off
REAL_BLOCK = [
    50, 46, 54, 48, 46, 54, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 48, 46, 48, 46, 48, 46, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 49, 46,
    53, 46, 52, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 13, 12521, 27432, 49, 50, 51, 52, 53, 54,
    55, 56, 57, 0, 1, 4, 0, 0, 0, 65402, 31, 586,
    0, 0, 32768, 65535, 6869, 0, 64259, 35974, 3214, 42965, 5000, 2500,
    0, 5867, 0, 0, 257, 1001, 2500, 2500,
]
# fmt: on


def block_with(**overrides: int) -> list[int]:
    block = list(REAL_BLOCK)
    for address, value in overrides.items():
        block[int(address.removeprefix("r")) - 1000] = value & 0xFFFF
    return block


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())
