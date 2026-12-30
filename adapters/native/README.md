# s7comm-interop native adapter

C++ adapter, server and client, around pinned and unmodified davenardella/snap7 (`versions.yaml` → `native_snap7.revision`).

Published image: `ghcr.io/otfabric/s7comm-interop-native`.

Scope, fixture catalog, and out-of-scope topics:
[repository README](../../README.md). Compatibility notes:
[docs/COMPATIBILITY.md](../../docs/COMPATIBILITY.md).

## Contract

The server has the same runtime environment variables as the Python image:

```text
SNAP_INTEROP_FIXTURE
SNAP_INTEROP_LISTEN_ADDRESS
SNAP_INTEROP_PORT
SNAP_INTEROP_LOG_FORMAT
SNAP_INTEROP_STATE_PATH
```

Read-only fixtures use Snap7 ResourceLess RW callbacks (see compatibility notes).
Snap7 is built with its own `build/linux/makefile` on every architecture.
The client role (`src/client.cpp`) is in the
[container contract](../../docs/CONTAINER_CONTRACT.md#commands).

## Build

From repository root:

```bash
make native
BUILD_PLATFORM=linux/arm64 make native
make smoke-native
```
