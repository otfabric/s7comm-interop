"""The server and the client of the image with each other, on the loopback interface."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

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
