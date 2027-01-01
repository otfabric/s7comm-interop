"""The server role: the library's own emulator, over TLS, serving one fixture."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import signal
import tempfile
import threading
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from s7commplus.protocol import ProtocolVersion
from s7commplus.server import S7CommPlusServer

from s7plus_interop.about import implementation, log_event
from s7plus_interop.capability import raise_bind_capability
from s7plus_interop.fixture import TYPES, FixtureError, declared, load


def certificate(folder: Path) -> tuple[str, str, str]:
    """Make a self-signed certificate for this run: its file, its key's file and its SHA-256."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(hours=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    (folder / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / "key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    digest = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    return str(folder / "cert.pem"), str(folder / "key.pem"), digest


def build(fixture: dict[str, Any], folder: Path) -> S7CommPlusServer:
    """The emulator with the blocks of the fixture, which a client can read only."""
    cpu = fixture["server"]
    if cpu.get("tags"):
        raise FixtureError("the library cannot declare tags (plus.areas)")
    server = S7CommPlusServer(
        protocol_version=ProtocolVersion.V2,
        device_string=cpu["device"],
        protection_level=cpu.get("accessLevel", 0),
        # Without a limit a long reply is one COTP data unit, larger than the 1024
        # octets that the server agrees to.
        max_response_pdu=900,
    )
    for block in cpu["blocks"]:
        recorded = block.get("recordedType")
        if recorded is None:
            layout = declared(block["members"])
            db = server.register_db(
                block["number"], layout.variables, len(layout.data), read_only=True
            )
            db.data[:] = layout.data
        else:
            reply = json.loads((folder / recorded["file"]).read_text(encoding="utf-8"))
            db = server.register_symbolic_db(
                block["number"],
                bytearray.fromhex(recorded["data"]).ljust(1024, b"\0"),
                int(recorded["type"], 16),
                bytes.fromhex(reply[recorded["name"]]),
                {
                    tuple(int(n, 16) for n in s["path"].split(".")): (
                        TYPES[s["type"]][0],
                        s["offset"],
                        s.get("bit", 0),
                    )
                    for s in recorded["symbols"]
                },
                read_only=True,
            )
        db.name = block["name"]
    for other in cpu.get("otherBlocks", []):
        server.register_program_object(
            int(other["object"], 16), other["class"], other["name"], other.get("number")
        )
    return server


def snapshot(path: str, fixture: dict[str, Any], status: str) -> None:
    """Write the state file of the contract. A S7comm-plus fixture has no areas."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    now = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    temporary.write_text(
        json.dumps(
            {
                "fixture": {"id": fixture["id"]},
                "implementation": implementation(),
                "serverStatus": status,
                "lastUpdateTime": now,
                "areas": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, target)


def run() -> int:
    """Serve the fixture of SNAP_INTEROP_FIXTURE until SIGTERM."""
    fixture_id = "unknown"
    state = os.environ.get("SNAP_INTEROP_STATE_PATH") or "/run/snap-interop/state.json"
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        address = os.environ.get("SNAP_INTEROP_LISTEN_ADDRESS") or "0.0.0.0"
        port = int(os.environ.get("SNAP_INTEROP_PORT") or "102")
        if not 1 <= port <= 65535:
            raise ValueError("SNAP_INTEROP_PORT is not 1 to 65535")
        path = os.environ.get("SNAP_INTEROP_FIXTURE") or "/fixtures/session.json"
        fixture = load(path)
        fixture_id = fixture["id"]
        log_event("info", "fixture_loaded", fixture_id, suite="s7commplus")
        server = build(fixture, Path(path).parent)
        snapshot(state, fixture, "starting")
        log_event("info", "server_starting", fixture_id, listen_address=address, port=port)
        raise_bind_capability()
        with tempfile.TemporaryDirectory() as folder:
            cert, key, digest = certificate(Path(folder))
            # The library reads the files again for a session with a password; there is none here.
            server.start(host=address, port=port, use_tls=True, tls_cert=cert, tls_key=key)
        snapshot(state, fixture, "ready")
        log_event(
            "info",
            "server_ready",
            fixture_id,
            port=port,
            certificate_sha256=digest,
            tls="offered",
            upstream_version=implementation()["upstreamVersion"],
        )
    except Exception as error:  # noqa: BLE001 - a start that fails is one log line and exit 1
        log_event("error", "fatal_error", fixture_id, error=str(error) or repr(error))
        return 1
    stop.wait()
    log_event("info", "server_stopping", fixture_id)
    server.stop()
    snapshot(state, fixture, "stopped")
    log_event("info", "server_stopped", fixture_id)
    return 0
