"""The server and the client of the image with each other, on the loopback interface."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from s7commplus.server import S7CommPlusServer

from s7plus_interop import about, client, main, server
from s7plus_interop.fixture import FixtureError, load

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "s7commplus"


@pytest.fixture
def session(tmp_path: Path) -> Iterator[list[str]]:
    """A server with the fixture session, and the options for a client of it."""
    path = FIXTURES / "session.json"
    emulator = server.build(load(str(path)), FIXTURES)
    cert, key, pin = server.certificate(tmp_path)
    emulator.start(host="127.0.0.1", port=0, use_tls=True, tls_cert=cert, tls_key=key)
    options = ["--host", "127.0.0.1", "--port", str(emulator.port)]
    yield ["plus-run-fixture", *options, "--pin", pin, "--fixture", str(path)]
    emulator.stop()


def document(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(capsys.readouterr().out)
    return loaded


def test_session(session: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert client.run(session) == client.OK
    doc = document(capsys)
    outcomes = {s["operation"]: s["outcome"] for s in doc["steps"]}
    assert outcomes.pop("wrong-certificate") == "certificate-refused"
    assert set(outcomes.values()) == {"success"}
    assert doc["steps"][0]["tlsVersion"] in ("TLSv1.2", "TLSv1.3")
    assert doc["steps"][1]["access"] == "full"
    assert [v["value"] for v in doc["steps"][3]["values"]] == [True, -1234]


def test_another_certificate_gives_no_session(
    session: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    session[session.index("--pin") + 1] = "0" * 64
    assert client.run(session) == client.CONNECTION
    doc = document(capsys)
    assert (doc["outcome"], doc["steps"]) == ("certificate-refused", [])


@pytest.fixture
def served(tmp_path: Path) -> Iterator[Callable[[str], list[str]]]:
    """Serves a fixture by name, and gives the options for a client of it."""
    running = []

    def serve(name: str) -> list[str]:
        path = FIXTURES / f"{name}.json"
        emulator = server.build(load(str(path)), FIXTURES)
        cert, key, pin = server.certificate(tmp_path)
        emulator.start(host="127.0.0.1", port=0, use_tls=True, tls_cert=cert, tls_key=key)
        running.append(emulator)
        options = ["--host", "127.0.0.1", "--port", str(emulator.port), "--timeout-ms", "1000"]
        return ["plus-run-fixture", *options, "--pin", pin, "--fixture", str(path)]

    yield serve
    for emulator in running:
        emulator.stop()


def lines(capsys: pytest.CaptureFixture[str]) -> tuple[dict[str, Any], list[str]]:
    """The document of the client, and the names that the server was asked to write."""
    parsed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    asked = [line["name"] for line in parsed if line.get("event") == "write_asked"]
    return next(p for p in parsed if p.get("document")), asked


@pytest.mark.parametrize(
    "name",
    [
        "write-disconnect",
        "write-no-answer",
        "write-recorded-structures",
        "write-refused",
        "write-scalars",
        "write-structures-replayed",
    ],
)
def test_writes_end_as_the_fixture_says(
    name: str, served: Callable[[str], list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    assert client.run(served(name)) == client.OK
    doc, asked = lines(capsys)
    steps = load(str(FIXTURES / f"{name}.json"))["expectations"]
    for expected, seen in zip(steps, doc["steps"], strict=True):
        assert seen["outcome"] == expected.get("outcome", "success"), (expected, seen)
        if expected["operation"] == "read":
            assert [v["value"] for v in seen["values"]] == [v["value"] for v in expected["values"]]
    unsent = ("not-sent", "name-unknown")
    writes = [e for e in steps if e["operation"] == "write" and e.get("outcome") not in unsent]
    assert asked == [e["name"] for e in writes]


def test_the_list_holds_for_writes_by_offset_as_well() -> None:
    emulator = server.build(load(str(FIXTURES / "write-refused.json")), FIXTURES)
    block = emulator._data_blocks[1]
    before = block.read(0, 4)
    area = 0x8A0E0001
    # The address of a range of octets, as the library has it for a block with standard access.
    assert not emulator._write_address(area, [3, 0, 2], b"\0\x09")
    assert not emulator._write_address(area, [10], b"\0\x09")
    assert not emulator._write_address(0x8A0E0002, [9], b"\0\x09")
    assert block.read(0, 4) == before
    assert emulator._write_address(area, [9], b"\0\x09")
    assert block.read(0, 4) == b"\0\x09" + before[2:]


def test_a_library_without_the_method_for_writes_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(S7CommPlusServer, "_write_address")
    with pytest.raises(FixtureError, match="_write_address"):
        server.build(load(str(FIXTURES / "session.json")), FIXTURES)


@pytest.mark.parametrize(
    "change",
    [
        {"writable": ["Mixed.Gone"]},
        {"writable": ["Other.Listed"]},
        {"writeFaults": [{"name": "Mixed.Other", "fault": "no-answer", "stored": True}]},
        {"writeFaults": [{"name": "Mixed.Listed", "fault": "nope", "stored": True}]},
    ],
)
def test_a_list_that_does_not_fit_the_blocks_is_refused(change: dict[str, Any]) -> None:
    fixture = load(str(FIXTURES / "write-refused.json"))
    fixture["server"].update(change)
    with pytest.raises(FixtureError):
        server.build(fixture, FIXTURES)


@pytest.mark.parametrize("host", ["192.168.0.1", "plc", "0.0.0.0", "127.0.0.1.example.com"])
def test_writes_go_to_this_machine_only(host: str) -> None:
    path = str(FIXTURES / "write-refused.json")
    options = ["--host", host, "--fixture", path, "--pin", "0" * 64]
    with pytest.raises(client.UsageError, match="on this machine"):
        client.run(["plus-run-fixture", *options])
    assert client.on_this_machine("127.0.0.1") and client.on_this_machine("::1")
    assert client.on_this_machine("localhost") and client.on_this_machine("host.docker.internal")


def test_every_fixture_is_served_or_refused_as_declared() -> None:
    for path in FIXTURES.glob("*.json"):
        fixture = load(str(path))
        if set(fixture["requires"]) <= set(about.SERVER):
            server.build(fixture, FIXTURES)
        else:
            with pytest.raises(FixtureError):
                server.build(fixture, FIXTURES)


@pytest.mark.parametrize(
    "args",
    [
        ["nope"],
        ["client"],
        ["client", "state"],
        ["client", "plus-run-fixture"],
        ["client", "plus-run-fixture", "--host", "h", "--fixture", "f", "--pin", "ABC"],
        ["client", "plus-run-fixture", "--host", "h", "--fixture", "f", "--pin", "0" * 64],
    ],
)
def test_usage_errors_exit_2(args: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["x", *args])
    with pytest.raises(SystemExit) as stop:
        main.main()
    assert stop.value.code == client.USAGE


def test_the_pins_are_those_of_the_installed_package() -> None:
    assert about.implementation()["upstreamVersion"] == about.UPSTREAM_VERSION
    assert about.implementation()["upstreamRevision"] == about.UPSTREAM_REVISION


def test_long_integers_are_texts() -> None:
    assert client.plain(2**64 - 1, "ULINT") == str(2**64 - 1)
    assert client.plain([1, 2], "LINT") == ["1", "2"]
    assert client.plain(5, "INT") == 5
    assert client.plain(True, "LWORD") is True


def test_durations_and_numbers_without_a_value_go_round() -> None:
    assert client.plain(timedelta(milliseconds=-1500), "TIME") == -1500
    assert client.plain(timedelta(microseconds=-1500), "LTIME") == "-1500000"
    assert client.native("-1500000", "LTIME") == -1500000
    for text in ("NaN", "Infinity", "-Infinity"):
        assert client.plain(client.native(text, "REAL")) == text
