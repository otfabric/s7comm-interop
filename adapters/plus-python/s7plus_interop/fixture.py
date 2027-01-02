"""The fixture of a S7comm-plus suite, and the octets of the blocks it declares."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FORMAT = "s7comm-interop-plus-fixture"
# The steps that write.
WRITES = ("write", "write-address")

# STEP 7 type -> the name the library has for it, its octets, and how a value is packed.
TYPES: dict[str, tuple[str, int, str]] = {
    "BOOL": ("Bool", 1, ""),
    "BYTE": ("Byte", 1, ">B"),
    "CHAR": ("Char", 1, ">B"),
    "WORD": ("Word", 2, ">H"),
    "INT": ("Int", 2, ">h"),
    "DWORD": ("DWord", 4, ">I"),
    "DINT": ("DInt", 4, ">i"),
    "REAL": ("Real", 4, ">f"),
    "LREAL": ("LReal", 8, ">d"),
    "USINT": ("USInt", 1, ">B"),
    "UINT": ("UInt", 2, ">H"),
    "UDINT": ("UDInt", 4, ">I"),
    "SINT": ("SInt", 1, ">b"),
    "ULINT": ("ULInt", 8, ">Q"),
    "LINT": ("LInt", 8, ">q"),
    "LWORD": ("LWord", 8, ">Q"),
    "STRING": ("String", 256, ""),
    "WSTRING": ("WString", 512, ""),
}


class FixtureError(ValueError):
    """The fixture cannot be served, or is none."""


@dataclass(frozen=True)
class Block:
    """A data block as register_db takes it, with its data."""

    variables: dict[str, tuple[str, int] | tuple[str, int, int]]
    data: bytearray


def load(path: str) -> dict[str, Any]:
    fixture = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(fixture, dict) or fixture.get("format") != FORMAT:
        raise FixtureError(f"its format is not {FORMAT}")
    return fixture


def writable(fixture: dict[str, Any]) -> frozenset[str]:
    """The full names of the values that a client may write: none, unless the fixture lists them."""
    return frozenset(fixture["server"].get("writable", []))


def pack(type_name: str, value: Any) -> bytes:
    """A value of a fixture in the octets of its type. 64-bit integers are decimal texts there."""
    if type_name == "STRING":
        text = str(value).encode("latin-1")
        return struct.pack(">BB", 254, len(text)) + text
    if type_name == "WSTRING":
        text = str(value).encode("utf-16-be")
        return struct.pack(">HH", 254, len(text) // 2) + text
    if type_name == "CHAR":
        return str(value).encode("latin-1")
    if type_name == "BOOL":
        return b"\1" if value else b"\0"
    if type_name in ("REAL", "LREAL"):
        return struct.pack(TYPES[type_name][2], float(value))
    return struct.pack(TYPES[type_name][2], int(value))


def declared(members: list[dict[str, Any]]) -> Block:
    """Lay the members out as STEP 7 does in a block with standard access.

    The library takes the offsets from its caller. Bools share an octet, a type of one
    octet follows at once, and every longer one starts at an even offset.
    """
    variables: dict[str, tuple[str, int] | tuple[str, int, int]] = {}
    data = bytearray(1024)
    offset = bit = 0
    for member in members:
        name, type_name = member["name"], member["type"]
        if type_name not in TYPES or "bounds" in member or "members" in member:
            raise FixtureError(
                f"{name}: the library cannot declare arrays, structures or {type_name}"
            )
        if type_name in ("STRING", "WSTRING") and member.get("length") != 254:
            raise FixtureError(f"{name}: the library declares texts of 254 characters only")
        library, size, _ = TYPES[type_name]
        if type_name == "BOOL":
            variables[name] = (library, offset, bit)
            if member.get("value"):
                data[offset] |= 1 << bit
            bit += 1
            if bit == 8:
                offset, bit = offset + 1, 0
            continue
        if bit:
            offset, bit = offset + 1, 0
        if size > 1:
            offset += offset % 2
        if offset + size > len(data):
            raise FixtureError(f"{name}: the block is longer than {len(data)} octets")
        variables[name] = (library, offset)
        if "value" in member:
            octets = pack(type_name, member["value"])
            data[offset : offset + len(octets)] = octets
        offset += size
    return Block(variables, data)
