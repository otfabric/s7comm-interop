# Capabilities

## Suites

S7comm is a family of two protocols, and each has a suite of its own. A result of
one says nothing about the other.

| Suite | Protocol | State |
| --- | --- | --- |
| classic | S7comm (protocol ID `0x32`): absolute addresses | every fixture and capability in this repository |
| S7commPlus | S7comm-plus (protocol ID `0x72`): access by name | planned: no adapter, fixture or capability token yet |

An adapter that does not speak the protocol of a suite is `skip-unsupported` there:
not a failure, and not a pass.

## Classic S7comm

A fixture's `requires` lists capability tokens (`fixtures/schema/fixture.schema.json`).
interop-probe runs every server with the same set, printed by `make capabilities`
(`internal/interop/capabilities.go`); a fixture that requires a token outside it is
reported as `skip-unsupported`, never as a pass. The references print their own
tokens per role (`print-capabilities`, [CONTAINER_CONTRACT.md](CONTAINER_CONTRACT.md)).

### As a server

| Capability | native | python | otfabric | Notes |
| --- | --- | --- | --- | --- |
| `area.db` | yes | yes | yes |  |
| `area.markers` | yes | yes | yes |  |
| `area.inputs` | yes | yes | yes |  |
| `area.outputs` | yes | yes | yes |  |
| `operation.read` | yes | yes | yes |  |
| `operation.write` | yes | yes | yes |  |
| `operation.bit` | yes | yes | yes |  |
| `operation.concurrent-read` | yes | yes | yes |  |
| `operation.reconnect` | yes | yes | yes | Client reconnect; server memory preserved |
| `operation.multi-item` | yes | yes | yes | Read Var and Write Var jobs of up to 20 items (Snap7's MaxVars), one outcome per item |
| `operation.word-length` | yes | yes | yes | S7ANY items with the word lengths CHAR, WORD, INT, DWORD, DINT and REAL; the data transport sizes of the answers differ, the bytes do not |
| `operation.pdu-negotiation` | yes | yes | yes | Setup Communication asking for 480 bytes or more is granted 480 |
| `operation.block-list` | yes | yes | no | User data, block functions, list blocks. otfabric does not serve the block functions: `unsupported`, a known difference (tests/known-differences.tsv) |
| `access.read-only-enforce` | yes | yes | yes | Reject normalised as `address-out-of-range` for native and python (item `0x0A`); otfabric sends `0x03`, `write-protected`, an intentional difference (tests/known-differences.tsv, [COMPATIBILITY.md](COMPATIBILITY.md#write-to-a-read-only-area-0x03-and-0x0a)) |

### As a client

| Capability | native | python | Notes |
| --- | --- | --- | --- |
| Areas, `operation.read`, `operation.write`, `operation.bit`, `operation.word-length`, `operation.concurrent-read`, `operation.reconnect`, `operation.pdu-negotiation`, `operation.block-list` | yes | yes | |
| `operation.multi-item` | yes | no | One job of several items, with an outcome per item. python-snap7's `write_multi_vars` sends a job per item, and its `read_multi_vars` has no outcome per item |
| `operation.multi-item-read` | (covered) | yes | One Read Var job of several byte items, when no item is refused. python-snap7 merges adjacent items first |
| Engineering operations | yes | yes | `clientOperations` of `print-capabilities` |

A fixture step a client cannot do makes that fixture `unsupported` for that client
(`scripts/interop-clients.sh`).

otfabric is our own go-s7comm server (`own/go-s7comm`), not a reference. Timers,
counters and block upload are deferred and have no token: see
[COMPATIBILITY.md](COMPATIBILITY.md).
