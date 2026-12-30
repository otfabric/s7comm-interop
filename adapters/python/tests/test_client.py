"""The client role against python-snap7's own server, in this process."""

from __future__ import annotations

import json
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from snap7.error import S7ProtocolError

from snap7_interop_server import client
from snap7_interop_server.adapter import Snap7ServerAdapter
from snap7_interop_server.fixture import load_compiled_fixture

COMPILED = Path(__file__).resolve().parents[3] / "fixtures" / "compiled"


def compiled(name: str) -> str:
    return str(COMPILED / f"{name}.compiled.json")


@pytest.fixture
def serve() -> Iterator[Any]:
    running: list[Snap7ServerAdapter] = []

    def start(name: str) -> int:
        fixture = load_compiled_fixture(compiled(name))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
        adapter = Snap7ServerAdapter()
        adapter.configure("127.0.0.1", port, fixture.pdu_size)
        adapter.register_fixture_areas(fixture)
        adapter.start()
        running.append(adapter)
        return port

    yield start
    for adapter in running:
        adapter.stop()


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, Any]]:
    status = client.run_command(["client", *args])
    return status, json.loads(capsys.readouterr().out)


def fixture_steps(capsys: pytest.CaptureFixture[str], port: int, name: str) -> list[dict[str, Any]]:
    status, doc = run(
        capsys,
        *("run-fixture", "--host", "127.0.0.1", "--port", str(port), "--fixture", compiled(name)),
    )
    assert (status, doc["outcome"], doc["result"]["fixture"]) == (0, "success", name)
    steps: list[dict[str, Any]] = doc["result"]["steps"]
    return steps


def test_reads_writes_and_refusals(capsys: pytest.CaptureFixture[str], serve: Any) -> None:
    steps = fixture_steps(capsys, serve("write-cycle"), "write-cycle")
    assert [s["outcome"] for s in steps] == ["success"] * 3
    assert steps[1]["bytesHex"]
    steps = fixture_steps(capsys, serve("out-of-range"), "out-of-range")
    assert [s["outcome"] for s in steps] == ["success"] + ["address-out-of-range"] * 3
    assert steps[1]["nativeError"] == "0x05"


def test_sessions(capsys: pytest.CaptureFixture[str], serve: Any) -> None:
    steps = fixture_steps(capsys, serve("reconnect-state"), "reconnect-state")
    assert [s["outcome"] for s in steps] == ["success"] * 3
    steps = fixture_steps(capsys, serve("concurrent-reads"), "concurrent-reads")
    assert len({c["bytesHex"] for c in steps[0]["clients"]}) == 1
    steps = fixture_steps(capsys, serve("pdu-negotiation"), "pdu-negotiation")
    assert [s.get("pduSize") for s in steps[:3]] == [480] * 3


def test_what_the_library_cannot_do_is_unsupported(
    capsys: pytest.CaptureFixture[str], serve: Any
) -> None:
    steps = fixture_steps(capsys, serve("multi-item-write"), "multi-item-write")
    assert [s["outcome"] for s in steps[:2]] == ["client-unsupported"] * 2
    assert steps[3]["bytesHex"] == "00" * 22  # and nothing was written in its place


def test_engineering(capsys: pytest.CaptureFixture[str], serve: Any) -> None:
    where = ["--host", "127.0.0.1", "--port", str(serve("out-of-range"))]
    status, doc = run(capsys, "szl", *where, "--id", "0x0011")
    got = doc["result"]
    assert status == 0 and got["recordLength"] == 28
    # The record header is the PLC's, not the one python-snap7 makes up.
    assert len(got["dataHex"]) == 2 * got["recordLength"] * got["recordCount"]
    status, doc = run(capsys, "block-list", *where, "--type", "DB")
    assert (status, doc["result"]["numbers"]) == (0, [1])
    status, doc = run(capsys, "szl", *where, "--id", "0x9999")
    assert (status, doc["outcome"], doc["nativeError"]) == (5, "refused", "0x8104")


def test_no_connection(capsys: pytest.CaptureFixture[str]) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    status, doc = run(capsys, "state", "--host", "127.0.0.1", "--port", port)
    assert (status, doc["outcome"]) == (6, "transport-failure")
    status, doc = run(
        capsys,
        *("run-fixture", "--host", "127.0.0.1", "--port", port, "--fixture", compiled("basic-db")),
    )
    assert (status, doc["outcome"], "result" in doc) == (6, "transport-failure", False)


@pytest.mark.parametrize(
    "args",
    [
        ["client"],
        ["client", "stop", "--host", "x"],
        ["client", "state"],
        ["client", "state", "--host"],
        ["client", "state", "--host", "x", "--password", "y"],
        ["client", "state", "--host", "x", "--port", "0"],
        ["client", "run-fixture", "--host", "x"],
        ["nonsense"],
    ],
)
def test_usage(capsys: pytest.CaptureFixture[str], args: list[str]) -> None:
    assert client.run_command(args) == 2
    assert "usage:" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("message", "outcome", "code"),
    [
        ("Read operation failed: Invalid address (0x05)", "address-out-of-range", "0x05"),
        ("Read operation failed: Object does not exist (0x0a)", "address-out-of-range", "0x0A"),
        ("Write operation failed: Accessing not allowed (0x03)", "write-protected", "0x03"),
        ("Write operation failed with S7 error code: 0x8104", "unsupported", "0x8104"),
        ("Data item is truncated", "protocol-failure", None),
    ],
)
def test_classify(message: str, outcome: str, code: str | None) -> None:
    assert client.classify(S7ProtocolError(message)) == (outcome, code, 5)


def test_an_unknown_exception_is_not_an_outcome() -> None:
    with pytest.raises(KeyError):
        client.classify(KeyError("a defect of the adapter"))


def test_capabilities(capsys: pytest.CaptureFixture[str]) -> None:
    assert client.run_command(["print-capabilities"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["roles"] == ["server", "client"]
    assert "operation.multi-item" in doc["server"]
    assert "operation.multi-item" not in doc["client"]
