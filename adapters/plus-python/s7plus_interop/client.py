"""The client role: the library's own client, over TLS with a pinned certificate.

It reports what it saw and judges nothing. What the library has no way to do is
client-unsupported, and never worked around.

It writes what a fixture says, and only that: no option names a value to write. It
sends nothing for a value that the fixture does not list as writable, and it plays a
fixture with writes against this machine only. It is a test of simulators and no
tool for a plant.
"""

from __future__ import annotations

import argparse
import datetime
import ipaddress
import json
import math
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from s7commplus.client import S7CommPlusClient
from s7commplus.error import (
    S7CertificateError,
    S7ConnectionError,
    S7Error,
    S7RequestError,
    S7ReturnValueError,
    S7TimeoutError,
)
from s7commplus.protocol import DataType

from s7plus_interop.about import OPERATIONS, implementation
from s7plus_interop.fixture import WRITES, load, pack, writable

OK, FAIL, USAGE, UNSUPPORTED, TIMEOUT, PROTOCOL, CONNECTION = range(7)
LONG = {"LWORD", "LINT", "ULINT"}
# 0 is a CPU without protection: both it and 1 permit everything.
ACCESS = {0: "full", 1: "full", 2: "read", 3: "hmi", 4: "none"}


class Unsupported(Exception):
    """The library has no way to do this."""


class NotSent(Exception):
    """The value was refused before anything was sent."""


class Refused(Exception):
    """The server refused the value, with an error of its own."""

    def __init__(self, return_value: int, message: str) -> None:
        super().__init__(message)
        self.return_value = return_value


class UsageError(Exception):
    """The command line is wrong."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Any:
        raise UsageError(message)


def note(doc: dict[str, Any], step: Callable[[], None]) -> int:
    """Run a step, and put its outcome and its error into doc. Gives the exit code."""
    outcome, code = "success", OK
    try:
        step()
    except Unsupported as error:
        outcome, code = "client-unsupported", UNSUPPORTED
        doc["error"] = str(error)
    except NotSent as error:
        outcome, code = "not-sent", PROTOCOL
        doc["error"] = str(error)
    except (Refused, S7ReturnValueError) as error:
        outcome, code = "refused", PROTOCOL
        doc["returnValue"] = f"0x{error.return_value & 0xFFFFFFFFFFFFFFFF:016X}"
        doc["error"] = str(error)
    except S7CertificateError as error:
        outcome, code = "certificate-refused", CONNECTION
        doc["error"] = str(error)
    except S7TimeoutError as error:
        outcome, code = "timeout", TIMEOUT
        doc["error"] = str(error)
    except (S7ConnectionError, OSError) as error:
        outcome, code = "transport-failure", CONNECTION
        doc["error"] = str(error)
    except KeyError as error:
        # The library raises it for a name that its list of the program does not have.
        outcome, code = "name-unknown", PROTOCOL
        doc["error"] = str(error)
    except (S7RequestError, S7Error) as error:
        outcome, code = "protocol-failure", PROTOCOL
        doc["error"] = str(error)
    except Exception as error:  # noqa: BLE001 - whatever the library raises is its outcome
        outcome, code = "client-failure", FAIL
        doc["error"] = repr(error)
    doc["outcome"] = outcome
    return code


def plain(value: Any, type_name: str = "") -> Any:
    """A value of the library as a fixture has it: 64-bit integers are decimal texts."""
    if isinstance(value, list):
        return [plain(v, type_name) for v in value]
    if isinstance(value, dict):
        return {str(k): plain(v, type_name) for k, v in value.items()}
    if isinstance(value, datetime.timedelta) and type_name in ("TIME", "LTIME"):
        # The library has microseconds. A fixture has the unit of the type.
        micros = value // datetime.timedelta(microseconds=1)
        return micros // 1000 if type_name == "TIME" else str(micros * 1000)
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else "Infinity" if value > 0 else "-Infinity"
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, datetime.date | datetime.time | datetime.timedelta):
            return str(value)
        return value
    return str(value) if type_name in LONG else value


def native(value: Any, type_name: str) -> Any:
    """A value of a fixture as the library takes it: the way back of plain()."""
    if isinstance(value, str) and type_name in (*LONG, "LTIME"):
        return int(value)
    if isinstance(value, str) and type_name in ("REAL", "LREAL"):
        return float(value)
    return value


def refused(error: S7RequestError) -> Exception:
    """What a failed write says. The library has the server's error in its message only."""
    text = str(error.__cause__ or error)
    found = re.search(r"(?:error|return value) (\d+)$", text)
    return Refused(int(found[1]), text) if found else error


def on_this_machine(host: str) -> bool:
    """A loopback address, or the name that Docker has for its host."""
    if host in ("localhost", "host.docker.internal"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Session:
    """One session, and the steps of a fixture on it."""

    def __init__(
        self, host: str, port: int, pin: str, timeout: float, listed: frozenset[str]
    ) -> None:
        self._listed = listed
        self._target = (host, port, pin, timeout)
        self.client = self._open(pin)

    def _open(self, pin: str) -> S7CommPlusClient:
        host, port, _, timeout = self._target
        client = S7CommPlusClient()
        client.connect(
            host,
            port,
            use_tls=True,
            tls_cert_fingerprint=pin,
            allow_legacy_key_fallback=False,
            timeout=timeout,
            explore_timeout=timeout,
        )
        return client

    def step(self, expected: dict[str, Any], doc: dict[str, Any]) -> None:
        name = str(expected["operation"]).replace("-", "_")
        method = getattr(self, "do_" + name, None)
        if method is None:
            raise Unsupported("unknown fixture operation")
        method(expected, doc)

    def do_session(self, _: dict[str, Any], doc: dict[str, Any]) -> None:
        info = self.client.device_info
        fingerprint = self.client.peer_certificate_fingerprint()
        doc["device"] = info.device_string if info else ""
        doc["certificateSha256"] = fingerprint.hex() if fingerprint else ""
        # The library has no call for the version of TLS, so it comes from its ssl object.
        tls = getattr(getattr(self.client, "_connection", None), "_ssl_object", None)
        doc["tlsVersion"] = tls.version() if tls else ""

    def do_access_level(self, _: dict[str, Any], doc: dict[str, Any]) -> None:
        level = self.client.protection_level
        doc["access"] = "unknown" if level is None else ACCESS.get(level, "unknown")

    def do_wrong_certificate(self, _: dict[str, Any], doc: dict[str, Any]) -> None:
        pin = self._target[2]
        self._open(("1" if pin[0] == "0" else "0") + pin[1:]).disconnect()

    def do_reconnect(self, _: dict[str, Any], doc: dict[str, Any]) -> None:
        self.client.disconnect()
        self.client = self._open(self._target[2])

    def do_list_blocks(self, _: dict[str, Any], doc: dict[str, Any]) -> None:
        doc["blocks"] = [
            {"number": b.number, "name": b.name} for b in self.client.list_datablocks()
        ]

    def do_browse(self, _: dict[str, Any], doc: dict[str, Any]) -> None:
        doc["members"] = [
            {"name": m["name"], "type": str(m["data_type"]).upper()} for m in self.client.browse()
        ]

    def _values(self, client: S7CommPlusClient, expected: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for wanted in expected["values"]:
            item: dict[str, Any] = {"name": wanted["name"]}

            def read(item: dict[str, Any] = item, type_name: str = wanted.get("type", "")) -> None:
                item["value"] = plain(client.read_value(item["name"]), type_name)

            note(item, read)
            out.append(item)
        return out

    def do_read(self, expected: dict[str, Any], doc: dict[str, Any]) -> None:
        doc["values"] = self._values(self.client, expected)

    def _may_send(self, expected: dict[str, Any]) -> None:
        if expected["name"] not in self._listed and not expected.get("unlisted"):
            raise NotSent(f"{expected['name']} is not in the list of writable values")

    def do_write(self, expected: dict[str, Any], doc: dict[str, Any]) -> None:
        """One value by name, with the type that the server gave for it."""
        self._may_send(expected)
        try:
            self.client.write_value(expected["name"], native(expected["value"], expected["type"]))
        except (TypeError, ValueError) as error:
            raise NotSent(str(error)) from error
        except S7ReturnValueError:
            raise
        except S7RequestError as error:
            raise refused(error) from error

    def do_write_address(self, expected: dict[str, Any], doc: dict[str, Any]) -> None:
        """One value at the address of a name, with the type and the checksum of the fixture."""
        if expected["type"] not in DataType.__members__:
            raise Unsupported(f"the library has no type {expected['type']} for a value")
        self._may_send(expected)
        tag = self.client.resolve_tag(expected["name"])
        try:
            self.client.write_symbolic(
                tag.access_area,
                list(tag.lids),
                pack(expected["type"], expected["value"]),
                expected.get("checksum", 0),
                datatype=DataType[expected["type"]],
            )
        except S7ReturnValueError:
            raise
        except S7RequestError as error:
            raise refused(error) from error

    def do_concurrent_read(self, expected: dict[str, Any], doc: dict[str, Any]) -> None:
        def one(_: int) -> list[dict[str, Any]]:
            client = self._open(self._target[2])
            try:
                return self._values(client, expected)
            finally:
                client.disconnect()

        count = expected["clients"]
        with ThreadPoolExecutor(count) as pool:
            doc["clients"] = list(pool.map(one, range(count)))

    def do_type_by_number(self, expected: dict[str, Any], doc: dict[str, Any]) -> None:
        """Ask for the type of one block alone, by the number that the block gives for it."""
        block = next(b for b in self.client.list_datablocks() if b.number == expected["block"])
        number = int.from_bytes(self.client.read_symbolic(block.rid, [1]), "big")
        doc["type"] = f"0x{number:08X}"
        doc["answerOctets"] = len(self.client.explore(number))


def run(args: list[str]) -> int:
    """`client plus-run-fixture`: one JSON document on stdout."""
    if not args or args[0] not in OPERATIONS:
        raise UsageError("client needs an operation: " + ", ".join(OPERATIONS))
    parser = _Parser(add_help=False, allow_abbrev=False)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=102)
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--pin", required=True)
    parser.add_argument("--timeout-ms", type=int, default=5000)
    options = parser.parse_args(args[1:])
    if not re.fullmatch("[0-9a-f]{64}", options.pin):
        raise UsageError("--pin is not the SHA-256 of a certificate, 64 lower-case digits")
    if not 1 <= options.port <= 65535 or options.timeout_ms < 1:
        raise UsageError("--port or --timeout-ms is out of range")
    try:
        fixture = load(options.fixture)
    except (OSError, ValueError) as error:
        raise UsageError(f"cannot read fixture {options.fixture}: {error}") from error
    if any(e["operation"] in WRITES for e in fixture["expectations"]) and not on_this_machine(
        options.host
    ):
        raise UsageError("a fixture with writes is for a server on this machine: --host 127.0.0.1")
    steps: list[dict[str, Any]] = []
    doc: dict[str, Any] = {
        "schemaVersion": "1.1",
        "document": "plus-client-result",
        "implementation": implementation(),
        "operation": "plus-run-fixture",
        "target": {"host": options.host, "port": options.port},
        "fixture": fixture["id"],
    }

    def play() -> None:
        session = Session(
            options.host,
            options.port,
            options.pin,
            options.timeout_ms / 1000,
            writable(fixture),
        )
        try:
            for index, expected in enumerate(fixture["expectations"]):
                step: dict[str, Any] = {"index": index, "operation": expected["operation"]}
                steps.append(step)
                note(step, lambda e=expected, s=step: session.step(e, s))  # type: ignore[misc]
        finally:
            session.client.disconnect()

    code = note(doc, play)
    doc["steps"] = steps
    sys.stdout.write(json.dumps(doc, separators=(",", ":"), ensure_ascii=False) + "\n")
    return code
