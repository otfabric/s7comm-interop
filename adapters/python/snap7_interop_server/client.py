"""The client role: python-snap7's own client behind the container contract.

It reports what it saw as one JSON document and judges nothing; interop-probe
compares that with a fixture's expectations. What python-snap7 cannot do is
reported as ``client-unsupported``, never worked around: its
``write_multi_vars`` sends one job per item, and its ``read_multi_vars`` sends
several items per job only for byte items and has no outcome per item.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import snap7
from snap7.error import S7ConnectionError, S7ProtocolError, S7TimeoutError
from snap7.type import Area, Block, Parameter, WordLen

from snap7_interop_server.log import ADAPTER_VERSION

OK, FAIL, USAGE, UNSUPPORTED, TIMEOUT, PROTOCOL, CONNECTION = range(7)

Document = dict[str, Any]

IMPLEMENTATION: Document = {
    "name": "python",
    "adapterVersion": ADAPTER_VERSION,
    "upstream": "python-snap7",
    "upstreamVersion": snap7.__version__,
    "independentEngine": True,
}

SERVER_CAPABILITIES = [
    "access.read-only-enforce",
    "area.db",
    "area.inputs",
    "area.markers",
    "area.outputs",
    "operation.bit",
    "operation.block-list",
    "operation.concurrent-read",
    "operation.multi-item",
    "operation.pdu-negotiation",
    "operation.read",
    "operation.reconnect",
    "operation.word-length",
    "operation.write",
]
# Without operation.multi-item: see the module's description.
CLIENT_CAPABILITIES = [
    c for c in SERVER_CAPABILITIES if c not in ("access.read-only-enforce", "operation.multi-item")
] + ["operation.multi-item-read"]

AREAS = {"db": Area.DB, "markers": Area.MK, "inputs": Area.PE, "outputs": Area.PA}
WORD_LENGTHS = {
    "byte": (WordLen.Byte, 1),
    "char": (WordLen.Char, 1),
    "word": (WordLen.Word, 2),
    "int": (WordLen.Int, 2),
    "dword": (WordLen.DWord, 4),
    "dint": (WordLen.DInt, 4),
    "real": (WordLen.Real, 4),
}
BLOCKS = {b.name: b for b in Block}


class UsageError(Exception):
    """The command line is wrong."""


class ClientUnsupported(Exception):
    """python-snap7 has no way to do this."""


@dataclass(frozen=True)
class Target:
    host: str
    port: int = 102
    rack: int = 0
    slot: int = 2
    pdu: int = 480
    timeout_ms: int = 5000


def classify(exc: BaseException) -> tuple[str, str | None, int]:
    """The normalized outcome, the S7 code and the exit code of a failed call.

    python-snap7 has the return code of the PLC only in its message.
    """
    if isinstance(exc, ClientUnsupported):
        return "client-unsupported", None, UNSUPPORTED
    if isinstance(exc, S7TimeoutError):
        return "timeout", None, TIMEOUT
    if isinstance(exc, S7ConnectionError | OSError):
        return "transport-failure", None, CONNECTION
    if isinstance(exc, S7ProtocolError | RuntimeError):
        found = re.search(r"0x([0-9a-fA-F]{2,4})\)?$", str(exc))
        code = int(found.group(1), 16) if found else None
        text = None if code is None else f"0x{code:02X}"
        if code in (0x05, 0x0A):
            return "address-out-of-range", text, PROTOCOL
        if code == 0x03:
            return "write-protected", text, PROTOCOL
        if code == 0x8104:
            return "unsupported", text, PROTOCOL
        return "protocol-failure", text, PROTOCOL
    raise exc


def refusal(doc: Document) -> None:
    """An engineering operation the PLC refused is ``refused``, whatever the code.

    The outcomes of a step name what is wrong with an address; a block or an SZL
    has none. ``nativeError`` keeps the code.
    """
    if doc["outcome"] not in ("transport-failure", "timeout") and "nativeError" in doc:
        doc["outcome"] = "refused"


def note(doc: Document, exc: BaseException | None = None) -> int:
    """Puts the outcome of a call, and its error when it failed, into doc."""
    if exc is None:
        doc["outcome"] = "success"
        return OK
    doc["outcome"], code, status = classify(exc)
    doc["error"] = str(exc)
    if code:
        doc["nativeError"] = code
    return status


def connect(target: Target, pdu: int | None = None) -> snap7.Client:
    client = snap7.Client()
    client.set_param(Parameter.RecvTimeout, target.timeout_ms)
    client.set_param(Parameter.PDURequest, pdu or target.pdu)
    client.connect(target.host, target.rack, target.slot, target.port)
    return client


def _access(exp: Document) -> tuple[Area, int, int, WordLen, int]:
    """Area, DB number, start, word length and element size of a step or item."""
    area = AREAS[exp["area"]["type"]]
    number = int(exp["area"].get("number", 0))
    start = int(exp.get("offset", 0))
    if "bit" in exp:
        return area, number, start * 8 + int(exp["bit"]), WordLen.Bit, 1
    word_len, size = WORD_LENGTHS[exp.get("wordLen", "byte")]
    return area, number, start, word_len, size


def _length(exp: Document) -> int:
    if "bit" in exp:
        return 1
    if exp.get("length"):
        return int(exp["length"])
    # A read without a length asks for as many bytes as it expects.
    return len(bytes.fromhex(exp["result"]["hex"]))


def read_step(client: snap7.Client, exp: Document, step: Document) -> None:
    area, number, start, word_len, size = _access(exp)
    data = client.read_area(area, number, start, _length(exp) // size, word_len)
    step["bytesHex"] = bytes(data).hex()


def write_step(client: snap7.Client, exp: Document, step: Document) -> None:
    del step
    area, number, start, word_len, _ = _access(exp)
    data = bytearray.fromhex(exp["data"]["hex"])
    if word_len == WordLen.Bit:
        data = bytearray([1 if data and data[0] else 0])
    client.write_area(area, number, start, data, word_len)


def multi_read_step(client: snap7.Client, exp: Document, step: Document) -> None:
    items = exp["items"]
    if any("bit" in it or it.get("wordLen", "byte") != "byte" for it in items):
        raise ClientUnsupported("read_multi_vars puts only byte items into one job")
    try:
        _, data = client.read_multi_vars(
            [
                {
                    "area": AREAS[it["area"]["type"]],
                    "db_number": int(it["area"].get("number", 0)),
                    "start": int(it.get("offset", 0)),
                    "size": _length(it),
                }
                for it in items
            ]
        )
    except S7ProtocolError as exc:
        raise ClientUnsupported(f"read_multi_vars has no outcome per item: {exc}") from exc
    step["items"] = [{"outcome": "success", "bytesHex": bytes(d).hex()} for d in data]


def multi_write_step(client: snap7.Client, exp: Document, step: Document) -> None:
    del client, exp, step
    raise ClientUnsupported("write_multi_vars sends one job per item")


def block_counts(client: snap7.Client) -> dict[str, int]:
    counts = client.list_blocks()
    types = ("OB", "FB", "FC", "DB", "SFB", "SFC", "SDB")
    return {t: int(getattr(counts, f"{t}Count")) for t in types}


def list_blocks_step(client: snap7.Client, exp: Document, step: Document) -> None:
    del exp
    step["blockCounts"] = block_counts(client)


STEPS: dict[str, Callable[[snap7.Client, Document, Document], None]] = {
    "read": read_step,
    "final-state": read_step,
    "rejected-read": read_step,
    "write": write_step,
    "rejected-write": write_step,
    "multi-read": multi_read_step,
    "multi-write": multi_write_step,
    "list-blocks": list_blocks_step,
}


def concurrent_step(target: Target, exp: Document, step: Document) -> None:
    def one(_: int) -> Document:
        seen: Document = {}
        try:
            client = connect(target)
            try:
                read_step(client, exp, seen)
            finally:
                client.disconnect()
            note(seen)
        except Exception as exc:  # classify raises what it does not know
            note(seen, exc)
        return seen

    count = max(int(exp.get("clients", 2)), 2)
    with ThreadPoolExecutor(max_workers=count) as pool:
        step["clients"] = list(pool.map(one, range(count)))
    failed = [c["outcome"] for c in step["clients"] if c["outcome"] != "success"]
    step["outcome"] = failed[0] if failed else "success"


def run_fixture(target: Target, path: str, doc: Document) -> int:
    try:
        fixture: Document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UsageError(f"cannot read fixture {path}: {exc}") from exc
    if (
        fixture.get("format") != "snap-interop-compiled-fixture"
        or fixture.get("formatVersion") != "1.0.0"
    ):
        raise UsageError(f"unsupported compiled fixture {path}")
    server = fixture["server"]
    target = replace(
        target,
        rack=int(server.get("rack", target.rack)),
        slot=int(server.get("slot", target.slot)),
    )
    doc["target"].update(rack=target.rack, slot=target.slot)
    client = connect(target)
    doc["pduSize"] = client.pdu_length
    steps: list[Document] = []
    try:
        for index, exp in enumerate(fixture["expectations"]):
            operation = exp["operation"]
            step: Document = {"index": index, "operation": operation}
            steps.append(step)
            try:
                if operation == "concurrent-read":
                    concurrent_step(target, exp, step)
                    continue
                if operation == "reconnect":
                    client.disconnect()
                    client = connect(target)
                elif operation == "negotiate":
                    own = connect(target, int(exp["pduSize"]))
                    step["pduSize"] = own.pdu_length
                    own.disconnect()
                elif operation in STEPS:
                    STEPS[operation](client, exp, step)
                else:
                    raise ClientUnsupported("unknown fixture operation")
                note(step)
            except Exception as exc:  # classify raises what it does not know
                note(step, exc)
    finally:
        client.disconnect()
    doc["result"] = {"fixture": fixture["fixture"]["id"], "steps": steps}
    return note(doc)


def _text(raw: bytes) -> str:
    return raw.split(b"\0")[0].decode("latin-1")


def _number(options: dict[str, str], key: str, default: str | None = None) -> int:
    value = options.get(key, default)
    if value is None:
        raise UsageError(f"--{key} is required")
    try:
        number = int(value, 0)
    except ValueError:
        number = -1
    if not 0 <= number <= 0xFFFF:
        raise UsageError(f"--{key} is not a number from 0 to 65535")
    return number


def _block(options: dict[str, str]) -> Block:
    try:
        return BLOCKS[options["type"]]
    except KeyError as exc:
        raise UsageError("--type is not a block type") from exc


def identity(client: snap7.Client, options: dict[str, str]) -> Document:
    del options
    order = client.get_order_code()
    cpu = client.get_cpu_info()
    return {
        "orderCode": _text(order.OrderCode),
        "version": f"{order.V1}.{order.V2}.{order.V3}",
        "moduleTypeName": _text(cpu.ModuleTypeName),
        "serialNumber": _text(cpu.SerialNumber),
        "systemName": _text(cpu.ASName),
        "copyright": _text(cpu.Copyright),
        "moduleName": _text(cpu.ModuleName),
    }


def state(client: snap7.Client, options: dict[str, str]) -> Document:
    del options
    names = {"S7CpuStatusRun": "run", "S7CpuStatusStop": "stop"}
    return {"state": names.get(client.get_cpu_state(), "unknown")}


def protection(client: snap7.Client, options: dict[str, str]) -> Document:
    del options
    p = client.get_protection()
    return {
        "levelSelector": p.sch_schal,
        "levelParameter": p.sch_par,
        "levelValid": p.sch_rel,
        "modeSelector": p.bart_sch,
        "startupSwitch": p.anl_sch,
    }


def blocks(client: snap7.Client, options: dict[str, str]) -> Document:
    del options
    return {"counts": block_counts(client)}


def block_list(client: snap7.Client, options: dict[str, str]) -> Document:
    numbers = client.list_blocks_of_type(_block(options), 0x2000)
    return {"type": options["type"], "numbers": sorted(int(n) for n in numbers)}


def block_info(client: snap7.Client, options: dict[str, str]) -> Document:
    # The dates are left out: python-snap7 gives them as raw bytes cut at a NUL.
    info = client.get_block_info(_block(options), _number(options, "number"))
    return {
        "type": options["type"],
        "number": info.BlkNumber,
        "language": info.BlkLang,
        "flags": info.BlkFlags,
        "mc7Size": info.MC7Size,
        "loadSize": info.LoadSize,
        "localData": info.LocalData,
        "sbbLength": info.SBBLength,
        "checksum": info.CheckSum,
        "version": info.Version,
        "author": _text(info.Author),
        "family": _text(info.Family),
        "header": _text(info.Header),
    }


def szl(client: snap7.Client, options: dict[str, str]) -> Document:
    ident, index = _number(options, "id"), _number(options, "index", "0")
    answer = client.read_szl(ident, index)
    # python-snap7's Header is not the PLC's: LengthDR is the size of Data, NDR
    # is 1, and Data starts with the PLC's record length and count.
    raw = bytes(answer.Data[: answer.Header.LengthDR])
    if len(raw) < 4:
        raise S7ProtocolError("the SZL answer has no header")
    length, count = int.from_bytes(raw[:2], "big"), int.from_bytes(raw[2:4], "big")
    return {
        "id": ident,
        "index": index,
        "recordLength": length,
        "recordCount": count,
        "dataHex": raw[4 : 4 + length * count].hex(),
    }


OPERATIONS: dict[str, Callable[[snap7.Client, dict[str, str]], Document]] = {
    "identity": identity,
    "state": state,
    "protection": protection,
    "blocks": blocks,
    "block-list": block_list,
    "block-info": block_info,
    "szl": szl,
}
CLIENT_OPERATIONS = ["run-fixture", *OPERATIONS]
OPTIONS = {
    "host", "port", "rack", "slot", "pdu", "timeout-ms", "fixture", "type", "number", "id", "index",
}  # fmt: skip


def _options(args: Sequence[str]) -> dict[str, str]:
    options: dict[str, str] = {}
    for i in range(0, len(args), 2):
        key = args[i]
        if not key.startswith("--") or key[2:] not in OPTIONS or i + 1 >= len(args):
            raise UsageError(f"unknown or incomplete option {key}")
        options[key[2:]] = args[i + 1]
    return options


def _ranged(options: dict[str, str], key: str, default: int, low: int, high: int) -> int:
    try:
        value = int(options.get(key, default))
    except ValueError:
        value = low - 1
    if not low <= value <= high:
        raise UsageError(f"--{key} is out of range")
    return value


def run_client(args: Sequence[str]) -> int:
    if not args or args[0] not in CLIENT_OPERATIONS:
        raise UsageError("client needs an operation")
    operation, options = args[0], _options(args[1:])
    if "host" not in options:
        raise UsageError("--host is required")
    if operation == "run-fixture" and "fixture" not in options:
        raise UsageError("--fixture is required")
    target = Target(
        host=options["host"],
        port=_ranged(options, "port", 102, 1, 65535),
        rack=_ranged(options, "rack", 0, 0, 7),
        slot=_ranged(options, "slot", 2, 0, 31),
        pdu=_ranged(options, "pdu", 480, 240, 960),
        timeout_ms=_ranged(options, "timeout-ms", 5000, 1, 600000),
    )
    doc: Document = {
        "schemaVersion": "1.0",
        "document": "client-result",
        "implementation": IMPLEMENTATION,
        "operation": operation,
        "target": {
            "host": target.host,
            "port": target.port,
            "rack": target.rack,
            "slot": target.slot,
        },
    }
    try:
        if operation == "run-fixture":
            status = run_fixture(target, options["fixture"], doc)
        else:
            client = connect(target)
            try:
                doc["pduSize"] = client.pdu_length
                doc["result"] = OPERATIONS[operation](client, options)
            finally:
                client.disconnect()
            status = note(doc)
    except UsageError:
        raise
    except Exception as exc:  # classify raises what it does not know
        status = note(doc, exc)
        if operation != "run-fixture":
            refusal(doc)
    print(json.dumps(doc, indent=2))
    return status


def run_command(args: Sequence[str]) -> int:
    """The commands of contract 1.2 beside the server; returns the exit code."""
    try:
        if list(args) == ["version"]:
            print(json.dumps(IMPLEMENTATION, indent=2))
            return OK
        if list(args) == ["print-capabilities"]:
            doc = {
                "schemaVersion": "1.0",
                "document": "capabilities",
                "implementation": IMPLEMENTATION,
                "roles": ["server", "client"],
                "server": SERVER_CAPABILITIES,
                "client": sorted(CLIENT_CAPABILITIES),
                "clientOperations": CLIENT_OPERATIONS,
            }
            print(json.dumps(doc, indent=2))
            return OK
        if args[0] == "client":
            return run_client(args[1:])
        raise UsageError(f"unknown command {args[0]}")
    except UsageError as exc:
        print(
            f"{exc}\nusage: s7comm-interop-python [version | print-capabilities"
            " | client <operation> --host HOST [options]]",
            file=sys.stderr,
        )
        return USAGE
