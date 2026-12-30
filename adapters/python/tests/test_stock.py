"""SNAP_INTEROP_PYTHON_SERVER=stock: python-snap7's own handlers answer."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest
import snap7
from snap7.type import Area

from snap7_interop_server import main as entry
from snap7_interop_server.adapter import Snap7ServerAdapter
from snap7_interop_server.capability import raise_bind_capability
from snap7_interop_server.fixture import load_compiled_fixture

COMPILED = Path(__file__).resolve().parents[3] / "fixtures" / "compiled"


@pytest.mark.parametrize(("stock", "code"), [(False, "0x0a"), (True, "0x03")])
def test_refused_write(stock: bool, code: str) -> None:
    fixture = load_compiled_fixture(str(COMPILED / "read-only-reject.compiled.json"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    adapter = Snap7ServerAdapter(stock=stock)
    adapter.configure("127.0.0.1", port, fixture.pdu_size)
    adapter.register_fixture_areas(fixture)
    adapter.start()
    client = snap7.Client()
    try:
        client.connect("127.0.0.1", 0, 2, port)
        before = client.read_area(Area.DB, 1, 0, 2)
        with pytest.raises(Exception, match=f"(?i){code}"):
            client.write_area(Area.DB, 1, 0, bytearray(b"\xff\xff"))
        assert client.read_area(Area.DB, 1, 0, 2) == before
    finally:
        client.disconnect()
        adapter.stop()


def test_unknown_handlers_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["s7comm-interop-python"])
    monkeypatch.setenv("SNAP_INTEROP_FIXTURE", str(COMPILED / "basic-db.compiled.json"))
    monkeypatch.setenv("SNAP_INTEROP_PYTHON_SERVER", "other")
    with pytest.raises(SystemExit, match="adapter or stock"):
        entry.main()


def test_capability_not_permitted_is_no_error() -> None:
    raise_bind_capability()
