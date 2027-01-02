# Fixtures

What the servers serve and what interop-probe expects of them. Schema:
[fixtures/schema/fixture.schema.json](../fixtures/schema/fixture.schema.json);
design: [ADR 0001](adr/0001-fixture-first-architecture.md) and
[ADR 0002](adr/0002-canonical-byte-compilation.md).

## Layout

| Path | Role |
| --- | --- |
| `fixtures/schema/fixture.schema.json` | Draft 2020-12 schema for source fixtures |
| `fixtures/canonical/` | Human-authored fixtures that must pass on both servers |
| `fixtures/compiled/` | Golden compiled artifacts (update only via `make fixtures-update`) |
| `fixtures/invalid/` | Fixtures that must fail validation with stable diagnostics |

## Canonical fixtures (interop matrix)

All of the following pass dual interop on the pinned native and Python images.

| ID | Description |
| --- | --- |
| `basic-db` | Smoke DB1 with a short hex prefix; primary health/smoke fixture |
| `write-cycle` | Accepted write mutates DB1 and is visible on subsequent read |
| `multiple-dbs` | Two DBs with distinct patterns (ReadDB/WriteDB) |
| `markers-io` | Markers, inputs, and outputs (ReadMerkers/ReadInputs/ReadOutputs) |
| `typed-values` | DB + markers with typed scalar patches |
| `integer-boundaries` | Signed/unsigned integer boundary bytes (big-endian) |
| `floating-point` | IEEE-754 float32/float64 patterns (big-endian) |
| `bit-access` | Bit reads and writes within a DB byte |
| `unaligned-range` | Unaligned multi-byte reads across odd offsets |
| `last-valid-byte` | Read at the last valid byte of a DB |
| `out-of-range` | Out-of-range read/write rejected as `address-out-of-range` |
| `read-only-reject` | Write to read-only DB rejected; memory unchanged on follow-up read |
| `large-read` | Large single-request DB read within negotiated PDU |
| `concurrent-reads` | Multiple simultaneous clients read identical bytes |
| `reconnect-state` | Write, reconnect client, observe preserved server memory |
| `multi-item-read` | Read Var jobs of several items: every area, odd lengths with fill bytes, bits, per-item errors, the 20-item limit |
| `multi-item-write` | Write Var jobs of several items: mixed areas, bits, a refused item among accepted ones, read back by a multi-item read |
| `multi-item-read-only` | A Write Var job with items for a read-only DB among read-write items: only those items are refused |
| `word-lengths` | S7ANY items with the word lengths CHAR, WORD, INT, DWORD, DINT and REAL, alone and in one job |
| `pdu-negotiation` | Setup Communication asking for 480, 960 and 2000 bytes is granted 480 |
| `large-write` | One Write Var item of 452 bytes and one Read Var item of 462 bytes: the limits of a 480-byte PDU |
| `block-list` | Block list (user data, block functions): the registered DBs, and no other block type |

Source: `fixtures/canonical/<id>.json`  
Compiled: `fixtures/compiled/<id>.compiled.json`

## Schema versions

A fixture declares `schemaVersion`. The compiler accepts `1.0.0` and `1.1.0`
and records the fixture's own version in the compiled artifact, so the
compiled form of a 1.0.0 fixture is unchanged. Version 1.1.0 adds, and a
1.0.0 fixture may not use (`E_EXPECTATION`):

| Field | For | Meaning |
| --- | --- | --- |
| `operation: multi-read`, `multi-write` | `items` | One Read Var or Write Var job of 1 to 20 items, each with `area`, `offset`, `length` or `bit`, `wordLen`, `data` (writes) and its own `result`. The step passes when every item does |
| `wordLen` | a read, write or item | `byte` (default), `char`, `word`, `int`, `dword`, `dint` or `real`: the S7ANY transport size. `length` or the data must be a whole number of elements; a bit has none |
| `operation: negotiate` | `pduSize`, `negotiatedPduSize` | A session of its own asking for `pduSize` in Setup Communication; the PDU size granted must be `negotiatedPduSize` |
| `operation: list-blocks` | `blockCounts` | The block list, counts by type (`OB`, `FC`, `FB`, `DB`, `SFC`, `SFB`, `SDB`) |

A multi-item, negotiate or list-blocks step may leave `result` out: success.
In a report, such a step's `bytesHex` and `wantHex` sum up the items
(`success:0102;address-out-of-range`), the PDU size (`pdu=480`) or the
counts (`DB=3,FB=0`), and `items` has each item's outcome.

## S7comm-plus fixtures

`fixtures/s7commplus/<id>.json` has a format of its own
([schema](../fixtures/schema/plus-fixture.schema.json)): blocks and tags with names,
types and values, and what a client must find. They are not compiled, because a
client reads them by name. [tests/plus-cases.tsv](../tests/plus-cases.tsv) lists them
with their capability tokens. `make validate` checks the list and the fixtures, and
`make plus-interop` runs each with every client against every server.

| ID | What it covers |
| --- | --- |
| `session` | The device, the certificate, the access level, the blocks, reads, a certificate that is not the expected one, a new connection, four clients at once |
| `scalars` | Every type that both references can declare |
| `structures` | Arrays (a bound below zero, two dimensions) and structures in structures |
| `text-arrays` | An array of texts |
| `areas` | Tags in markers, inputs and outputs |
| `recorded-structures` | The recorded types of a CPU, replayed. The values are made up |
| `other-blocks` | Blocks that are no data blocks: a list leaves them out |
| `access-refused` | Access level 4, a client without a password |
| `type-by-number` | One type asked for by its number, not with all types |
| `write-scalars` | One [write](#writes) of each: Bool, the integers, the bit strings, Real, LReal |
| `write-durations` | Writes of Time and LTime |
| `write-structures` | Writes of an element of an array, of members of a structure and of a direct member |
| `write-structures-replayed` | The same block on a server that only replays types |
| `write-recorded-structures` | Writes of elements and members in the recorded types of a CPU. The values are made up |
| `write-refused` | A value that is not listed, a block without a listed value, another type, a name that is not there |
| `write-type` | A value of another type, sent past the checks of the client library |
| `write-checksum` | The checksum of the symbol in a write: right, none, wrong |
| `write-not-finite` | NaN and an infinity, which a client should refuse |
| `write-no-answer` | The answer to a write never comes |
| `write-disconnect` | The connection ends after a write |

`scripts/plus-interop.sh` also asks each server for a session without TLS, which a
server of this suite should end (`plus-tls.<server>.without-tls`). It passes when the
connection closes and the server's log has the library's reason: a server that crashes
closes it as well.

The recordings are in `fixtures/s7commplus/recordings/`:

| File | What it is |
| --- | --- |
| `types_structures.json` | The types of a CPU, recorded by others. From s7commplus-python, under its [MIT licence](../fixtures/s7commplus/recordings/LICENSE) |
| `types_made_line.json` | **No recording of a CPU.** The answer of s7comm-java-server 0.2.2 to a request for the types of the block in `write-structures`, made here. The emulator of s7commplus-python cannot declare arrays, and replays it in `write-structures-replayed`. So that fixture shows that one reference can work with the types of the other, and nothing about a controller |

### Writes

A fixture with writes has `schemaVersion` 1.1, requires `plus.write`, and has in `server`:

| Field | Meaning |
| --- | --- |
| `writable` | The full names of the values that may be written. A server refuses every other one |
| `writeFaults` | `name`, `fault` (`no-answer` or `disconnect`) and `stored`: what happens after the server got the write, and whether it stored the value |

and these steps in `expectations`:

| Step | Meaning |
| --- | --- |
| `write` | `name`, `type` and `value`, with the call that a library has for a write by name. `unlisted: true` is for a value that `writable` does not list, where the server must refuse |
| `write-address` | The same at the address of the name, with the type of the fixture and its `checksum`, past the checks of the library |

`errorCode` is the error of a refused step: the low 16 bits of `returnValue`, with a sign.
A fixture has it only where a reply of a CPU is recorded.

`make validate` holds each such fixture to this: it reads every value of every block
before the first write and after each write (after `reconnect` where the connection is
gone), and it expects exactly what the writes so far leave. So a server that changes a
value beside the one that was written fails.

Time is a number of milliseconds and LTime a text with nanoseconds. Numbers that are
not finite are the texts `NaN`, `Infinity` and `-Infinity`.

`BindingMarker` in `write-structures` is an array of five made-up DWords that no client may
write. It is a place for a consumer's test, and has no meaning here.

## Invalid fixtures (compiler / schema gate)

These must **fail** `fixturectl validate` (used by `make test`):

| File | Intent |
| --- | --- |
| `invalid-bounds.json` | Hex initializer exceeds declared area size |
| `invalid-duplicate-area.json` | Duplicate DB1 areas rejected |
| `invalid-overlap.json` | Typed patches overlap without explicit replace |
| `invalid-type-range.json` | `uint8` value outside 0..255 |

## Adding a fixture

1. Author `fixtures/canonical/<id>.json` against the schema.
2. Declare `requires` capabilities the servers must advertise.
3. Add expectations with normalized outcomes or hex payloads.
4. Run `make fixtures-update` then `make fixtures-check`.
5. Run `FIXTURE=<id> make interop` and keep both servers green.
6. Document differences in [COMPATIBILITY.md](COMPATIBILITY.md) if needed.
7. Update this catalog, [tests/cases.tsv](../tests/cases.tsv) (`make validate` checks it) and [go-s7comm-coverage.md](go-s7comm-coverage.md).

## Cases and known differences

`scripts/interop.sh <a> <b>` runs every fixture of [tests/cases.tsv](../tests/cases.tsv)
against two servers and writes `reports/<fixture>/` and `reports/results.json`
(interop-result-v1, one result `fixture.<id>` per fixture). A failing step that
[tests/known-differences.tsv](../tests/known-differences.tsv) lists for the adapter that failed
it is a `known-difference` with a waiver; an entry that no longer reproduces
fails the run. A step with items (a multi-item job) is waived item by item:
each failing item needs its own row, `<step>.<item>`, with that item's
outcome, every other item of the step must pass, and a failure of the job
itself is never waived. Entries are classified differences, not bugs, each explained in
[COMPATIBILITY.md](COMPATIBILITY.md). The published references have no entry.

## Fixture example

Minimal source shape (see [fixtures/canonical/basic-db.json](../fixtures/canonical/basic-db.json) for a real fixture):

```json
{
  "$schema": "../schema/fixture.schema.json",
  "schemaVersion": "1.0.0",
  "id": "basic-db",
  "description": "Single zero-filled DB1 with a short hex prefix for smoke reads",
  "requires": ["area.db", "operation.read"],
  "server": { "rack": 0, "slot": 2, "pduSize": 480 },
  "areas": [
    {
      "type": "db",
      "number": 1,
      "size": 64,
      "access": "read-write",
      "initial": { "hex": "0102030405060708" }
    }
  ],
  "expectations": [
    {
      "operation": "read",
      "area": { "type": "db", "number": 1 },
      "offset": 0,
      "length": 8,
      "result": { "hex": "0102030405060708" }
    }
  ]
}
```

Typed values are compiled once into canonical bytes. Adapters do not encode types themselves.

