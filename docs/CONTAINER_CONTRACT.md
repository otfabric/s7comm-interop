# Container contract

Contract version **1.4** (`contract_version` in [versions.yaml](../versions.yaml)). It records what the images do today: the independent references `ghcr.io/otfabric/s7comm-interop-native` (Snap7) and `ghcr.io/otfabric/s7comm-interop-python` (python-snap7), and our own `ghcr.io/otfabric/s7comm-interop-otfabric` (go-s7comm server, see [Our own stack](#our-own-stack-otfabric)). Without arguments an image is a server. Since 1.2 the two references are clients too: see [Commands](#commands). Since 1.3 two more images follow it that are built locally and not published: `s7comm-interop-java` and `s7comm-interop-plus-python`, with a suite for [S7comm-plus](#s7comm-plus). Since 1.4 that suite has [writes](#writes). Nothing changed for the published images in 1.3 and 1.4.

## Commands

Added in 1.2, for the references. The otfabric image has `version` only.

| Command | What it does |
|---|---|
| (none) | Serves a fixture: the rest of this document, unchanged since 1.0 |
| `version` | Prints what the image is: `name`, `adapterVersion`, `upstream`, `upstreamVersion`, `upstreamRevision` (Snap7), `independentEngine` |
| `print-capabilities` | Prints its roles, its capability tokens per role and its client operations ([capabilities-v1](../schemas/capabilities-v1.schema.json)). [tests/capabilities.tsv](../tests/capabilities.tsv) has the same tokens |
| `client <operation> --host HOST [options]` | Runs one operation of the implementation's own client and prints one document ([client-result-v1](../schemas/client-result-v1.schema.json)) |

A client needs no capability: run it with `--cap-drop ALL`, and `--security-opt no-new-privileges` if you like. Only a server uses one ([Privileges](#privileges)).

### Client operations

| Operation | Options | `result` |
|---|---|---|
| `run-fixture` | `--fixture FILE` (compiled) | What the client saw for each expectation of the fixture, in order. Rack and slot come from the fixture |
| `identity` | | Order code, firmware version and names, from SZL `0x0011` and `0x001C` |
| `state` | | `run`, `stop` or `unknown`, from SZL `0x0424` |
| `protection` | | The five words of SZL `0x0232` index 4 |
| `blocks` | | Block counts by type |
| `block-list` | `--type OB\|DB\|SDB\|FC\|SFC\|FB\|SFB` | Block numbers, sorted |
| `block-info` | `--type`, `--number` | Block information. The dates are those of Snap7 and of the Java client. The java adapter leaves out `sbbLength`, which its library does not give |
| `szl` | `--id`, `--index` (default 0), decimal or `0x` | Record length, record count and the records |

Options of all: `--port` (102), `--rack` (0), `--slot` (2), `--pdu` (480), `--timeout-ms` (5000). The host may be a name; it is resolved to an IPv4 address. No operation writes, except the writes of a fixture; none starts, stops, loads or deletes anything, and none takes a password.

### What a client document says

A client reports, it does not judge: `run-fixture` never reads an expected value to decide an outcome (a read without a length takes its length from the expected bytes). `interop-probe judge` compares the document with the fixture. The outcomes:

| Outcome | Meaning |
|---|---|
| `success`, `address-out-of-range`, `write-protected`, `unsupported`, `transport-failure`, `protocol-failure` | As interop-probe has them |
| `refused` | The PLC refused an engineering operation, or Snap7 has no name for the code of a refused item. `nativeError` has the code |
| `timeout` | No answer in time |
| `client-unsupported` | The library has no way to do this. Never worked around, never a pass |
| `client-failure` | The adapter failed |

`nativeError` and `error` are the library's own and are not compared.

## Environment

| Variable | Default in the image | Meaning |
|---|---|---|
| `SNAP_INTEROP_FIXTURE` | `/fixtures/basic-db.compiled.json` | Compiled fixture to serve. Required by the servers. |
| `SNAP_INTEROP_LISTEN_ADDRESS` | `0.0.0.0` | Listen address. |
| `SNAP_INTEROP_PORT` | `102` | Listen port, 1..65535. |
| `SNAP_INTEROP_LOG_FORMAT` | `json` | Log format. |
| `SNAP_INTEROP_STATE_PATH` | `/run/snap-interop/state.json` | Atomic diagnostic state snapshot. |
| `SNAP_INTEROP_PYTHON_SERVER` | `adapter` | Python image only, since 1.2. `adapter`: the adapter answers Read Var and Write Var, aligned with native Snap7. `stock`: python-snap7's own handlers do ([COMPATIBILITY.md](COMPATIBILITY.md#who-answers)). |

Publish a non-privileged host port (suggested: `1102` for native, `2102` for python).

## Lifecycle

- A missing or invalid fixture is rejected before readiness.
- `server_ready` is logged only after the server accepts connections.
- `SIGTERM` stops the server cleanly (`server_stopping`, `server_stopped` in the python server).
- Both images have a Docker health check on a TCP connect to `SNAP_INTEROP_PORT`.
- Compose and the smoke tests run them with a read-only root filesystem, `cap_drop: ALL` and `NET_BIND_SERVICE`.

## Privileges

All roles run as an unprivileged user.

| Role | Capability |
|---|---|
| Client, `version`, `print-capabilities` | none |
| Server on a port from 1024 | none |
| Server on port 102 | `NET_BIND_SERVICE` where the kernel reserves the ports below 1024. Docker's default for a container's own network reserves none; `--network host` and other runtimes can |

In the references the capability is permitted to the executable, not effective, since 1.2: the server raises it before it binds, a client never does, and the program starts without it. Before 1.2 it was effective, and the kernel refused to start the images without `NET_BIND_SERVICE`. The otfabric image has no file capability, so it needs a runtime that does not reserve port 102, or another `SNAP_INTEROP_PORT`.

## S7comm-plus

Added in 1.3, for the images `java` and `plus-python`.

- **Server.** `SNAP_INTEROP_FIXTURE` is a file of `fixtures/s7commplus/`. The server makes a certificate at each start, and `server_ready` has its SHA-256 as `certificate_sha256`. It takes no password. A server that refuses a session without TLS closes the connection and logs the event `security_refused`, with the library's own words as `detail`.
- **Client.** `client plus-run-fixture --fixture FILE --host HOST --pin SHA256HEX [--port 102] [--timeout-ms 5000]` runs the steps of a fixture with the library's own client and prints one document ([plus-client-result-v1](../schemas/plus-client-result-v1.schema.json)). The client refuses a server with another certificate. It reads, and writes only as [Writes](#writes) says. Mount a writable `/tmp`: s7commplus-python needs one.
- **Outcomes** of a step: `success`, `refused` with the CPU's `returnValue`, `name-unknown`, `certificate-refused`, `client-unsupported`, `not-sent` (since 1.4: refused before anything was sent), and the others of a client document. A client that declares the token of a step does not answer `client-unsupported` there. `certificate-refused` has an `error` that names the SHA-256 of the certificate that the client saw, and `session` has the `tlsVersion`. Exit codes are those of the other client operations.
- **Capabilities** have the prefix `plus.` ([CAPABILITIES.md](CAPABILITIES.md#s7comm-plus)).

The Java image serves both suites: the format of the fixture chooses.

### Writes

Added in 1.4. They test a client and a server against each other. **They are no tool for a plant**, and no part of them is meant for a controller.

What a fixture says (`schemaVersion` 1.1, [FIXTURES.md](FIXTURES.md#writes)): `server.writable` lists the full name of each value that may be written, and `server.writeFaults` what goes wrong after the server got a write. A fixture without them is served as before, and its server takes no write.

- **Server.** It refuses a write to every value that `writable` does not list, and the value keeps what it had. It logs `write_asked` for each item of a write, with `name` and `stored`, and `write_fault` with `name` and `fault` for a fault. A write that the library refuses before it knows the name may have no line.
  - `no-answer`: the server sends nothing for the request. The connection stays open.
  - `disconnect`: the server closes the connection without an answer.
  - `stored` says for both whether the value has changed. A client cannot know.
- **Client.** The step `write` writes one value by its name with the call that the library has for it. The step `write-address` sends the type and the checksum of the fixture to the address of a name, past the checks of the library. An adapter never repeats a write.
- **Outcomes.** `success`, `refused` with `returnValue`, `name-unknown`, `not-sent`, `timeout` and `transport-failure`. After the last two nobody knows whether the value has changed.

How the commands keep a write within the harness:

1. A write comes from a step of a fixture. No option, no variable and no argument names a value or a number to write.
2. A client sends nothing for a value that `writable` does not list: `not-sent`. The one exception is a step with `unlisted: true`, which tests that the server refuses. `make validate` accepts it only where the fixture expects `refused`.
3. A client takes a fixture with writes only for a server on this machine: `--host` is a loopback address, `localhost` or `host.docker.internal`. Every other host is a usage error (exit 2) before it connects.
4. It needs the SHA-256 of the certificate, which a server of this harness makes at each start, and logs. So a client that was given the line of such a server does not write to another one, also when something else answers on the port.
5. `scripts/plus-interop.sh` gives the client the network of the server's container, and compares the `write_asked` lines of the server with the steps of the fixture. A write that no step asks for, a write that is sent twice and a `not-sent` that was sent are failures.

## Log

One JSON object per line with `timestamp`, `level`, `implementation`, `event`, `fixture_id`, `adapter_version` and event fields. Events include `server_starting`, `server_ready` and `fatal_error`, and `security_refused`, `write_asked` and `write_fault` for S7comm-plus.

## Exit codes

Of the server role:

| Code | Native | Python, java, plus-python | otfabric |
|---|---|---|---|
| 0 | clean stop | clean stop | clean stop |
| 1 | fixture or startup failure | fixture or startup failure, and invalid configuration | fixture or startup failure |
| 2 | missing fixture variable or invalid port | not used | missing fixture variable, invalid port, unknown command |

The other commands of the references use the organisation's exit codes (`otfabric/engineering` `standards/interoperability.md`): 0 done, 1 the adapter failed, 2 usage, 3 the client cannot do it, 4 timeout, 5 refused by the PLC or a protocol error, 6 no connection. `run-fixture` exits 0 when it ran every step, whatever the steps saw. The server role converges at the next major version of the contract.

## Fixtures and capabilities

Fixtures follow [`fixtures/schema/fixture.schema.json`](../fixtures/schema/fixture.schema.json). A fixture's `requires` lists capability tokens; `internal/interop` skips a fixture with a missing capability explicitly (`skip-unsupported`), never as a pass. Differences between the two servers are in [COMPATIBILITY.md](COMPATIBILITY.md).

## Our own stack (otfabric)

`ghcr.io/otfabric/s7comm-interop-otfabric` runs OT Fabric's go-s7comm `server` package behind this contract, so S7 clients can test against our stack the way they test against the references. Adapter name `otfabric`. It is **not an independent implementation** of S7comm: results against it are never evidence for go-s7comm, and it is not part of a harness release ([own/go-s7comm/README.md](../own/go-s7comm/README.md)).

Added in 1.1, for this image only (the references are unchanged):

- `version` prints what the image reports about itself, one JSON object: `name` (`otfabric`), `adapterVersion`, `upstream` (`go-s7comm`), `upstreamVersion`, `upstreamRevision` and `independentEngine` (`false`).
- The state snapshot's `implementation` is that same object; the `server_ready` event carries `upstream`, `upstream_version` and `independent_engine`.
- The image holds the compiled fixtures under `/fixtures`, so it starts without a mount.

Its answers use the Siemens item return codes. One differs from the references, which send `0x0A` for a write to a read-only area: otfabric sends `0x03` (accessing the object not allowed), which interop-probe reports as `write-protected` where the `read-only-reject` fixture expects `address-out-of-range` ([COMPATIBILITY.md](COMPATIBILITY.md#write-to-a-read-only-area-0x03-and-0x0a)). That is an intentional difference, listed in `tests/known-differences.tsv`; the fixture is unchanged.

