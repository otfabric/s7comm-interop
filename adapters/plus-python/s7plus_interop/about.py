"""What the image says of itself, and its log."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from importlib import metadata
from typing import Any

ADAPTER_VERSION = "0.2.0"
# The commit of the release's tag. The image has the wheel of that release from
# PyPI, pinned by its hash in requirements.txt.
UPSTREAM_VERSION = "0.11.0"
UPSTREAM_REVISION = "d8dd2a1546e5238cee3a6fbd71e2dea9536b0ec0"

_BOTH = [
    "plus.access-level",
    "plus.block-list",
    "plus.browse",
    "plus.read",
    "plus.session",
    "plus.structures",
    "plus.type-by-number",
    "plus.write",
]
# The server cannot declare arrays or structures, so it replays recorded ones.
SERVER = sorted(
    {
        *_BOTH,
        "plus.other-blocks",
        "plus.recorded-types",
        "plus.write-disconnect",
        "plus.write-no-answer",
    }
    - {"plus.structures"}
)
CLIENT = sorted(
    {*_BOTH, "plus.access-refused", "plus.areas", "plus.durations", "plus.write-address"}
)
OPERATIONS = ["plus-run-fixture"]


def implementation() -> dict[str, Any]:
    """The implementation fields of every document."""
    release = metadata.version("s7commplus")
    return {
        "name": "plus-python",
        "adapterVersion": ADAPTER_VERSION,
        "upstream": "s7commplus",
        "upstreamVersion": release,
        # A candidate build has another release, whose commit it does not know.
        "upstreamRevision": UPSTREAM_REVISION if release == UPSTREAM_VERSION else "unknown",
        "independentEngine": True,
    }


def version() -> dict[str, Any]:
    return {
        **implementation(),
        "license": "MIT; its dictionaries LGPL-3.0-or-later",
        "patches": [],
        "evidence": "An emulator and a client, no real controller. The package names HarpoS7 and "
        "S7CommPlusDriver as sources, so agreement with an implementation that names the same is "
        "not independent proof. See /licenses.",
    }


def capabilities() -> dict[str, Any]:
    return {
        "schemaVersion": "1.1",
        "document": "capabilities",
        "implementation": implementation(),
        "roles": ["server", "client"],
        "server": SERVER,
        "client": CLIENT,
        "clientOperations": OPERATIONS,
    }


def log_event(level: str, event: str, fixture_id: str, **fields: Any) -> None:
    """One JSON line with the fields of the container contract."""
    line = {
        "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "level": level,
        "implementation": "plus-python",
        "event": event,
        "fixture_id": fixture_id,
        "adapter_version": ADAPTER_VERSION,
        **fields,
    }
    sys.stdout.write(json.dumps(line, separators=(",", ": ")) + "\n")
    sys.stdout.flush()
