"""The layout of a declared block: the library takes it from the adapter."""

from __future__ import annotations

import struct

import pytest

from s7plus_interop.fixture import TYPES, FixtureError, declared, load


def member(name: str, type_name: str, value: object = None, **more: object) -> dict[str, object]:
    return {"name": name, "type": type_name, **({} if value is None else {"value": value}), **more}


def test_bools_share_octets_and_long_types_start_at_even_offsets() -> None:
    bools = [member(f"B{i}", "BOOL", i == 8) for i in range(9)]
    block = declared([*bools, member("Small", "BYTE", 0xA5), member("Int", "INT", -2)])
    assert block.variables["B7"] == ("Bool", 0, 7)
    assert block.variables["B8"] == ("Bool", 1, 0)
    assert block.variables["Small"] == ("Byte", 2)
    assert block.variables["Int"] == ("Int", 4)
    assert bytes(block.data[:6]) == b"\x00\x01\xa5\x00\xff\xfe"


def test_every_type_is_packed() -> None:
    values: dict[str, object] = {
        "CHAR": "C",
        "STRING": "hello",
        "WSTRING": "wäh",
        "REAL": 3.5,
        "LREAL": -2.25,
        "ULINT": str(2**64 - 1),
        "LINT": str(-(2**63)),
    }
    for name in TYPES:
        more = {"length": 254} if name in ("STRING", "WSTRING") else {}
        block = declared([member("X", name, values.get(name, 1), **more)])
        assert any(block.data), name
    text = declared([member("X", "WSTRING", "wäh", length=254)]).data
    assert bytes(text[:10]) == struct.pack(">HH", 254, 3) + "wäh".encode("utf-16-be")
    assert bytes(declared([member("X", "ULINT", str(2**64 - 1))]).data[:8]) == b"\xff" * 8


@pytest.mark.parametrize(
    "bad",
    [
        member("X", "INT", bounds=[0, 1]),
        {"name": "X", "type": "STRUCT", "members": []},
        member("X", "STRING", "a", length=10),
        member("X", "DTL"),
    ],
)
def test_what_the_library_cannot_declare_is_refused(bad: dict[str, object]) -> None:
    with pytest.raises(FixtureError):
        declared([bad])


def test_a_block_that_is_too_long_is_refused() -> None:
    with pytest.raises(FixtureError, match="longer than"):
        declared([member(f"S{i}", "WSTRING", "a", length=254) for i in range(3)])


def test_another_format_is_refused(tmp_path: object) -> None:
    path = f"{tmp_path}/f.json"
    with open(path, "w", encoding="utf-8") as file:
        file.write('{"format": "snap-interop-compiled-fixture"}')
    with pytest.raises(FixtureError):
        load(path)
