# Capabilities

## Suites

S7comm is a family of two protocols, and each has a suite of its own. A result of
one says nothing about the other.

| Suite | Protocol | State |
| --- | --- | --- |
| classic | S7comm (protocol ID `0x32`): absolute addresses | the adapters `native`, `python` and `java`, and every fixture in `fixtures/canonical/` |
| S7commPlus | S7comm-plus (protocol ID `0x72`) over TLS: access by name | the adapters `java` and `plus-python`, which are not published ([below](#s7comm-plus)) |

An adapter that does not speak the protocol of a suite is `skip-unsupported` there:
not a failure, and not a pass.

## Classic S7comm

A fixture's `requires` lists capability tokens (`fixtures/schema/fixture.schema.json`).
interop-probe runs every server with the same set, printed by `make capabilities`
(`internal/interop/capabilities.go`); a fixture that requires a token outside it is
reported as `skip-unsupported`, never as a pass. The references print their own
tokens per role (`print-capabilities`, [CONTAINER_CONTRACT.md](CONTAINER_CONTRACT.md)).

### As a server

| Capability | native | python | java | otfabric | Notes |
| --- | --- | --- | --- | --- | --- |
| `area.db` | yes | yes | yes | yes |  |
| `area.markers` | yes | yes | yes | yes |  |
| `area.inputs` | yes | yes | yes | yes |  |
| `area.outputs` | yes | yes | yes | yes |  |
| `operation.read` | yes | yes | yes | yes |  |
| `operation.write` | yes | yes | yes | yes |  |
| `operation.bit` | yes | yes | yes | yes |  |
| `operation.concurrent-read` | yes | yes | yes | yes |  |
| `operation.reconnect` | yes | yes | yes | yes | Client reconnect; server memory preserved |
| `operation.multi-item` | yes | yes | yes | yes | Read Var and Write Var jobs of up to 20 items (Snap7's MaxVars), one outcome per item |
| `operation.word-length` | yes | yes | yes | yes | S7ANY items with the word lengths CHAR, WORD, INT, DWORD, DINT and REAL; the data transport sizes of the answers differ, the bytes do not |
| `operation.pdu-negotiation` | yes | yes | yes | yes | Setup Communication asking for 480 bytes or more is granted 480 |
| `operation.block-list` | yes | yes | yes | yes | User data, block functions, list blocks. otfabric serves them since v0.31.0; its images up to v0.30.0 refuse them |
| `access.read-only-enforce` | yes | yes | yes | yes | Reject normalised as `address-out-of-range` for native and python (item `0x0A`); java and otfabric send `0x03`, `write-protected`, a known difference (tests/known-differences.tsv, [COMPATIBILITY.md](COMPATIBILITY.md#write-to-a-read-only-area-0x03-and-0x0a)) |

### As a client

| Capability | native | python | java | Notes |
| --- | --- | --- | --- | --- |
| Areas, `operation.read`, `operation.write`, `operation.bit`, `operation.concurrent-read`, `operation.reconnect`, `operation.pdu-negotiation`, `operation.block-list` | yes | yes | yes | |
| `operation.word-length` | yes | yes | no | s7comm-java-client asks for bytes, whatever the type |
| `operation.multi-item` | yes | no | yes | One job of several items, with an outcome per item. python-snap7's `write_multi_vars` sends a job per item, and its `read_multi_vars` has no outcome per item |
| `operation.multi-item-read` | (covered) | yes | (covered) | One Read Var job of several byte items, when no item is refused. python-snap7 merges adjacent items first |
| Engineering operations | yes | yes | yes | `clientOperations` of `print-capabilities` |

A fixture step a client cannot do makes that fixture `unsupported` for that client
(`scripts/interop-clients.sh`). A client that declares every token of the fixture can
do it: `client-unsupported` is a failure then.

[tests/expected-unsupported.tsv](../tests/expected-unsupported.tsv) lists every result
of the client suites that is `unsupported`, with its reason. An `unsupported` result
that is not listed fails the run, and so does a listed one that is no longer
`unsupported`.

[tests/capabilities.tsv](../tests/capabilities.tsv) has the tokens and the client
operations of each adapter. The smoke tests and the client suites compare it with
what the images print. So a token that disappears, and a new one, both need a change
there and here, even when every result stays the same.

otfabric is our own go-s7comm server (`own/go-s7comm`), not a reference. Timers,
counters and block upload are deferred and have no token: see
[COMPATIBILITY.md](COMPATIBILITY.md).

## S7comm-plus

Over TLS only. No adapter has a capability for a password, a login or the older
session keys, and none offers one.

| Capability | java server | plus-python server | java client | plus-python client | Notes |
| --- | --- | --- | --- | --- | --- |
| `plus.session` | yes | yes | yes | yes | TLS, the device, the pinned certificate, reconnect, several clients |
| `plus.access-level` | yes | yes | yes | yes | The level that the CPU reports |
| `plus.access-refused` | yes | no | yes | yes | Without access, the list of blocks is refused. The emulator refuses nothing |
| `plus.block-list` | yes | yes | yes | yes | Data blocks, by number and name |
| `plus.browse` | yes | yes | yes | yes | Names and types of a block |
| `plus.read` | yes | yes | yes | yes | Values by name |
| `plus.structures` | yes | no | yes | yes | Arrays and structures that the fixture declares |
| `plus.areas` | yes | no | yes | yes | Tags in markers, inputs and outputs. plus-python names them otherwise, a known difference |
| `plus.recorded-types` | no | yes | (covered) | (covered) | The server replays recorded types |
| `plus.other-blocks` | no | yes | (covered) | (covered) | Blocks in the program that are no data blocks |
| `plus.type-by-number` | no | yes | no | yes | One type asked for by its number |
| `plus.durations` | yes | no | yes | yes | Time and LTime |
| `plus.write` | yes | yes | yes | yes | Writes of one value by name, to the values that the fixture lists |
| `plus.write-address` | (covered) | (covered) | no | yes | The client can send a type and a checksum of the fixture's choice |
| `plus.symbol-checksum` | yes | no | (covered) | (covered) | The server compares the checksum of a symbol in a write |
| `plus.write-no-answer` | yes | yes | (covered) | (covered) | A fault: the answer to a write never comes |
| `plus.write-disconnect` | no | yes | (covered) | (covered) | A fault: the connection ends after a write. The Java library has no call that ends one connection |

The fixture `type-by-number` does not require `plus.type-by-number`. So a server
that refuses such a request shows up as a known difference, and is not skipped. It is
the same for `write-checksum` and `plus.symbol-checksum`. A fixture that requires a token the server does not print is `unsupported`; so is a
step that the client's library cannot do, when the client does not declare the token
of that step. Both have to be in
[tests/expected-unsupported.tsv](../tests/expected-unsupported.tsv), as above.
