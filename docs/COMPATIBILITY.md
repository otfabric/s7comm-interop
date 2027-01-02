# Compatibility notes

Upstream constraints and classified differences between the native Snap7 adapter
and the pure-Python adapter.

Do not encode unresolved assumptions into the fixture schema. Characterize
behavior first, then document it here and in fixture `requires` / capabilities.

Human-facing scope summary: [README.md](../README.md).

## Status

Snap7 is the official repository since v0.10.0, at the commit that is version 1.4.3
of its HISTORY.txt, built unmodified. v0.1.0 to v0.9.2 had the SCADACS fork
(1.4.0 lineage, `f6ff903`). Every result in this document is of the unmodified
upstream; a result with a patch of ours would say so, and there is none.

Both adapters consume the same compiled fixtures. Black-box equivalence is gated
by `make interop`. The canonical matrix (22 fixtures) passes on pinned
`linux/amd64` and `linux/arm64` images.

## Native Snap7

| Topic | Finding | Impact |
| --- | --- | --- |
| Pinned revision | `30f37da3114024a71ba93f7fd855c680b97a406f` (davenardella/snap7) | Native Dockerfile + `versions.yaml` |
| License | LGPL-3.0-or-later | Dynamic link; notices in `THIRD_PARTY_NOTICES.md` and image `/usr/share/doc/snap7/` |
| Architectures | One upstream makefile, `build/linux/makefile`, without architecture flags | `linux/amd64` and `linux/arm64` images |
| Port 102 without root | `CAP_NET_BIND_SERVICE`, permitted by `setcap` and raised by the server only | [Privileges](CONTAINER_CONTRACT.md#privileges) |
| Area registration | `Srv_RegisterArea` keeps caller-owned buffers | Do not reallocate registered vectors |
| Access policy | RegisterArea ignores `access`; RO fixtures use ResourceLess RW callback | Rejected RO writes → item code `0x0A` → normalized `address-out-of-range` |
| Out-of-range | RegisterArea path → item code `0x05` | Normalized `address-out-of-range` |
| Concurrent clients | Supported | `concurrent-reads` |
| Timers / counters | **deferred** | Not in schema v1 |
| Identify / SZL / CPU state | Answered since v0.10.0 with fixed values; the fork refused every SZL with `0xD402` | [Engineering operations](#engineering-operations) |
| Multi-item jobs in read-only mode | Correct since v0.10.0. The fork crashed (SIGSEGV) on Read Var jobs of 11 items or more | None; checked with 9 to 20 items and with an answer beyond the PDU, on `linux/amd64` and `linux/arm64` |
| Multi-item write after a REAL or CHAR item | The server looks for the next item in the wrong place and refuses it with `0x07` | `word-lengths` writes REAL alone. [davenardella/snap7#4](https://github.com/davenardella/snap7/issues/4), with the cause and a fix |
| Refused read | Declares a data length of 4 and sends no data; a recorded S7-300 declares 0. [davenardella/snap7#48](https://github.com/davenardella/snap7/issues/48) | A client that checks the length refuses the answer ([below](#as-clients)) |
| Word lengths in read-only mode | The ResourceLess callback refuses CHAR, INT and DINT items (`0x0A`) | `word-lengths` has no read-only area |
| Event codes | Implementation diagnostics only | Not part of interop pass/fail |

## Pure-Python (`python-snap7`)

| Topic | Finding | Impact |
| --- | --- | --- |
| Pinned release | `python-snap7==3.9.1` | `adapters/python/requirements.txt` |
| Server API | `InteropServer` subclass of `snap7.server.Server` | Aligns OOR / bit / RO with native Snap7 |
| Native library | Absent from wheel; build/test assert no `libsnap7` | Release-blocking if violated |
| Access policy | Stock `register_area(read_only=True)` (since 3.6.0) refuses with item `0x03`; the adapter does not use it and refuses with `0x0A` | Matches native ResourceLess surface |
| Out-of-range | Stock answers item `0x05` for reads, and since 3.9.0 refuses the whole write with `0x05` as well (3.8.0 truncated it); the adapter returns item `0x05` for both in its own handlers | Matches native RegisterArea |
| Bit writes | Stock writes one bit since 3.9.0 (3.8.0 overwrote the whole byte); the adapter writes one bit in its own handler | Matches native Snap7 |
| Multi-item Read Var / Write Var | 3.2.1 answered one item (4 bytes of DB1, or the first item written); 3.8.0 parses every item, and the adapter's single-item override answered `0x05` for them. Since v0.8.0 the adapter answers each item with the single-item rules (bit items by bit number, `0x05`, `0x0A`, `0x07` for missing data), padding all but the last to even length | `adapters/python/tests/test_multi_item.py`; fixtures `multi-item-read`, `multi-item-write`, `multi-item-read-only` |
| Data length of a write | Stock 3.8.0 read the REAL (`0x07`) length in bits and wrote 1 byte of 4; 3.9.0 reads the REAL, BIT and DINTEGER lengths in bytes. The adapter reads REAL and OCTET STRING lengths in bytes, DINTEGER (`0x06`) in bits, and refuses data that does not fill the item with `0x07`, as native Snap7 does | `adapters/python/tests/test_multi_item.py`; fixture `word-lengths` |
| Concurrent clients | Thread-per-client | `concurrent-reads` |
| Timers / counters | **deferred** | Not in schema v1 |
| Identify / SZL / CPU state | Answered with fixed values | [Engineering operations](#engineering-operations) |
| Refused read | Stock and adapter differ; since v0.10.0 the adapter declares a data length of 0, as a recorded S7-300 does (before: 4, copied from Snap7) | `out-of-range` |

## Who answers

A result is evidence for the implementation that made the answer, and part of the
answers are made by our adapters. This table says which.

| Role | Made by the implementation | Made by our adapter |
| --- | --- | --- |
| native server | Everything on a fixture without a read-only area | On a fixture with one: the bytes of a read and the decision to refuse, in Snap7's callback. Snap7 makes the codes and the PDU |
| python server | Connection, setup, PDU size, block functions, SZL | Every Read Var and Write Var answer (`InteropServer`), aligned with native Snap7 |
| python server, `SNAP_INTEROP_PYTHON_SERVER=stock` | Everything | Nothing |
| java server | Everything. Read-only areas are the library's own | Nothing but the registration of the areas |
| native client, python client, java client | The requests, the decoding, the error | The name of the outcome (`docs/CONTAINER_CONTRACT.md`); the original is in `nativeError` and `error` |

So a Read Var or Write Var result of the python server is not evidence for
python-snap7 by itself. `make interop-stock` gives that evidence, in CI on both
architectures, by running every fixture with python-snap7's own handlers:

| Fixtures | Stock python-snap7 | What the pass of the python server rests on |
| --- | --- | --- |
| 20 of 22 | pass | python-snap7 gives the same result by itself: independent of Snap7 and of the adapter |
| `read-only-reject`, `multi-item-read-only` | known difference: `0x03` instead of `0x0A` | the adapter: agreement with native Snap7 by construction |

A recorded CPU 1214C sends `0x03`, as stock python-snap7 does
([below](#write-to-a-read-only-area-0x03-and-0x0a)). The fixtures compare outcomes and
bytes, not every byte of a PDU: the cases that the fixtures leave out are in the table
of [Characterisation](#characterisation-of-the-schema-11-operations), whose python
column is the adapter's.

## Capabilities

The capability tokens and which adapter has them: [CAPABILITIES.md](CAPABILITIES.md).

## Known differences (classified)

| Topic | Native | Python | Interop handling |
| --- | --- | --- | --- |
| Distinct `write-protected` (item `0x03`) | ResourceLess callback fails as not-available (`0x0A`) | Matches native with `0x0A` | Fixture `read-only-reject` expects `address-out-of-range`; follow-up read proves bytes unchanged. Our own `otfabric` image (not a reference) sends `0x03`, reported as `write-protected`: an intentional difference, listed in `tests/known-differences.tsv` ([below](#write-to-a-read-only-area-0x03-and-0x0a)) |
| Identify / SZL / CPU state | Its own fixed values | Its own fixed values | Not in the fixtures: the values are made up. The clients are compared on them ([below](#engineering-operations)) |
| Timers / counters | Deferred | Deferred | Not in schema v1 until characterized |
| Block list | Answered | Answered, identical | Fixture `block-list`. The `otfabric` images of go-s7comm up to v0.30.0 refuse it (`0x8104`): their adapter gave the server no blocks |

## Characterisation of the schema 1.1 operations

Probed before writing the 1.1.0 fixtures and again with raw PDUs for the pin of
v0.10.0, which changed two rows (marked): native Snap7,
python-snap7 3.9.0 behind the adapter, and the `otfabric` image (go-s7comm
v0.27.0), all with a 480-byte PDU and raw S7 PDUs. A fixture covers only what
both references agree on; the rest is recorded here.

**In the fixtures (the references agree)**

| Behaviour | native | python | otfabric |
| --- | --- | --- | --- |
| Multi-item Read Var: mixed areas, bits, odd lengths with a fill byte, per-item `0x05` and `0x0A` | yes | yes | yes |
| 20 items in one job | yes | yes | yes |
| Multi-item Write Var: items applied one by one, a refused item among accepted ones | yes | yes | yes |
| Multi-item write with read-only items | `0x0A` per item | `0x0A` per item | `0x03` per item (known difference) |
| Reads with CHAR, WORD, INT, DWORD, DINT, REAL items | same bytes | same bytes | same bytes |
| Writes with WORD and DWORD (`0x04`), INT (`0x05`), REAL (`0x07`, length in bytes) | accepted | accepted | accepted |
| Setup Communication asking for 480, 960, 2000 | 480 | 480 | 480 |
| Write of 452 bytes, read of 462 bytes (a full 480-byte PDU) | accepted | accepted | accepted |
| Block list | DB count, other types 0 | identical | the same; `0x8104` in the images up to v0.30.0 |

The data transport size of a read answer differs (native: `0x09` for CHAR,
`0x05` for INT and DINT, `0x07` for REAL; python: `0x04`); the probe decodes
each to the same bytes. Native's fill byte is not initialised (for example
`0xb7`); the probe ignores fill bytes.

**Not in the fixtures (the references differ, or a server fails)**

| Case | native | python | otfabric |
| --- | --- | --- | --- |
| Setup Communication asking for 240 or 100 | 480 | 240, 100 | 240, 100 |
| Read Var of 21 or 30 items | answers the first 20 (`0414`) | answers all | answers all |
| Read answer larger than the PDU (463 or 600 bytes, or 2 × 300) | answered (beyond the PDU) | answered (beyond the PDU) | `0x8500` |
| Write request of 453 bytes (one byte over the PDU) | accepted | accepted | connection closed |
| Multi-item read of 11 to 15 or more items, read-only mode | answered (v0.10.0; the fork crashed) | answered | answered |
| BIT read with count 2 | `0x05` | success | `0x05` |
| DINT write, data transport `0x06`, length in bytes | `0x07` (reads it as bits) | `0x07` since v0.9.0 | accepted (reads it as bytes, as Wireshark does) |
| Write data shorter than the item | `0x07` | `0x07` since v0.9.0 | `0x07` |
| Data transport size `0x00` | accepted | accepted | `0x8104` |
| Element count 0 | success | success | `0x05` |
| Unknown area code | `0x0A` | `0x05` | `0x0A` |
| Read transport size `0x00` | `0x05` | success | `0x06` |
| Syntax ID `0xB0` | ignored | ignored | `0x8104` |
| Byte read with the bit bits of the address set | `0x05` | success | `0x05` |
| Timers and counters | `0x0A` | `0x0A` | `0x0A` (no fixture can register them) |
| Unknown function `0x99` | no answer (timeout) | `0x8001`, ROSCTR 2 | `0x8104` |
| PLC stop | accepted | accepted | `0x8104` |
| SZL `0x0011`, `0x001C`, `0x0424`, `0x0131`, `0x0000` | answered (v0.10.0; the fork refused with `d402`) | answered | `0x8104` |
| Read clock | answered (time-dependent) | answered (time-dependent) | `0x8104` |

The crash of the fork was in Snap7's ResourceLess path, which the adapter uses only
for a fixture with a read-only area. It is reported to the fork as
[SCADACS/snap7#27](https://github.com/SCADACS/snap7/issues/27) and tracked in
[#46](https://github.com/otfabric/s7comm-interop/issues/46); the official repository
has it fixed.

## The Java libraries, classic S7comm

s7comm-java 0.2.2 is a third pair of a server and a client. It is built locally
and not published ([ADR 0007](adr/0007-s7commplus-suite.md)).

**Lineage.** Written in Java with its own codec. Its NOTICE names no source for
classic S7comm. Its documents say
that it was tested against Snap7, python-snap7 and images of this harness, and that no
physical CPU was tried. So it is likely independent of the Snap7 family, by its own
word; that it was compared with the family is certain.

| Case | java | native and python |
| --- | --- | --- |
| Write to a read-only DB | `0x03`, as a recorded S7-1200 | `0x0A` ([below](#write-to-a-read-only-area-0x03-and-0x0a)) |
| List of a block type without blocks | refused with `0xD209`; its own client gives an empty list for that | refused, and their clients say so |

The other 20 fixtures pass on it. Its client passes the same fixtures on every
server, except `word-lengths`: it asks for bytes whatever the type, so that
fixture is `unsupported`. It confirms two rows of the table under
[As clients](#as-clients), the missing header of Snap7's server and the firmware version
of Snap7's client, and shows one more:

| Case | What happens | Side |
| --- | --- | --- |
| Names of the CPU, on python-snap7's server | The record length and count of SZL `0x001C` are zero. The Java client reads records and finds none; the others read at fixed offsets | python-snap7's server |

## As clients

Snap7's and python-snap7's own clients run the fixtures against both servers
(`make interop-clients`). Snap7's client passes all 22 on both. python-snap7's
client passes 18 of 22 on its own server; the three multi-item fixtures and
`word-lengths` need one job of several items, which it does not have
([CAPABILITIES.md](CAPABILITIES.md#as-a-client)). They count as unsupported.

A pair of a client and a server from the same library is not independent
evidence. The pairs that are: Snap7's client with python-snap7's server, and
python-snap7's client with Snap7's server.
Even there the answers of the python server are the adapter's
([Who answers](#who-answers)).

Known differences ([tests/known-client-differences.tsv](../tests/known-client-differences.tsv)):

| Case | What happens | Side |
| --- | --- | --- |
| python-snap7's client reads out of range on Snap7's server | "Data item is truncated": the answer is `05 00 00 04` and has no data. The recorded S7-300 answers `0A 00 00 00`. [davenardella/snap7#48](https://github.com/davenardella/snap7/issues/48) | Snap7's server |
| Information about a block that does not exist, on Snap7's server | The S7 header of the answer is never set, so it holds what was in memory: zeros, or the header of an earlier answer. Snap7's client does not check it; python-snap7 reports a protocol error. Recorded S7-300 CPUs answer with a header and 26 bytes. [davenardella/snap7#49](https://github.com/davenardella/snap7/issues/49) | Snap7's server |
| Firmware version, on Snap7's server | Snap7's client says 32.9.9, python-snap7 3.2.6. Snap7's client takes the last 3 bytes of the list, here the record of the boot loader | Snap7's client |

python-snap7's `read_szl` returns a header of its own (the size, 1 record) and leaves
the PLC's record length and count in the data. The adapter reads them there.

## Engineering operations

Identity, CPU state, protection, block counts, block list, block information and
SZL are compared between the clients: both ask one server and must see the same
([tests/client-operations.tsv](../tests/client-operations.tsv), results
`agreement.<server>.<operation>`). This proves that two implementations read the
same bytes alike. It proves nothing about the values: both servers make them up,
and neither set is a recorded CPU.

Clients that all see the same refusal agree as well, and a server that loses a
service would look like that. So every operation needs a success, except where
[tests/expected-refusals.tsv](../tests/expected-refusals.tsv) lists the refusal: an
SZL or a block that does not exist, the list of a type without blocks on Snap7's
server, the Java server and ours, and what our server does not serve (SZL: identity,
CPU state, protection).

### Write to a read-only area: `0x03` and `0x0A`

The `read-only-reject` fixture records what Snap7 and python-snap7 do, not
Siemens conformance. Both references answer a write to a read-only DB with item
code `0x0A`; our `otfabric` image answers `0x03`. That is an intentional
semantic difference, not a bug on either side.

| Source | `0x03` | `0x05` | `0x0A` |
|---|---|---|---|
| Siemens, STEP 7 V20, [Use of FETCH/WRITE (S7-300, S7-400)](https://docs.tia.siemens.cloud/r/en-us/v20/editing-devices-and-networks/configure-networks/communication-via-connections/connection-types-s7-300-s7-400-s7-1500/fetch/write-mode-s7-300-s7-400/use-of-fetch/write-s7-300-s7-400), diagnostic-buffer codes | Object access is not allowed | Invalid address (syntax ID, range, type, bit number) | The object does not exist, or the range limit was exceeded |
| Wireshark [packet-s7comm.c](https://github.com/wireshark/wireshark/blob/master/epan/dissectors/packet-s7comm.c), item return values | Accessing the object not allowed | Invalid address | Object does not exist |
| Apache PLC4X S7 model, [DataTransportErrorCode](https://github.com/apache/plc4x/blob/develop/plc4go/protocols/s7/readwrite/model/DataTransportErrorCode.go) | `ACCESS_DENIED` | `INVALID_ADDRESS` | `NOT_FOUND` |
| python-snap7 3.9.1 (the python adapter's pin) `S7_RETURN_CODES` (client) | Accessing the object not allowed | Invalid address | Object does not exist |
| Snap7 (SCADACS f6ff903) `s7_types.h` | not defined | `Code7AddressOutOfRange` | `Code7ResItemNotAvailable` |
| Recorded: CPU 1214C DC/DC/DC (S7-1200, firmware V4.2), DB write-protected, PUT/GET on ([capture](https://github.com/gijzelaerr/python-snap7/issues/976#issuecomment-6800464989)) | sent for a write to the write-protected DB | | |

- The Siemens table is published for the FETCH/WRITE diagnostic buffer, not
  explicitly for the S7comm Write Var item byte; its values and meanings agree
  with the other sources.
- Why the references send `0x0A`: Snap7 has no read-only areas. The native
  adapter refuses the write in its ResourceLess callback, and Snap7 turns any
  refused callback into `Code7ResItemNotAvailable` (`0x0A`). The python adapter
  copies that surface on purpose. python-snap7's own `Server` has read-only
  areas since 3.6.0 (`register_area(..., read_only=True)`) and refuses a write
  to one with `0x03`, citing the same S7-1214C capture; the adapter keeps
  `0x0A` so that the two references agree.
- `0x0A` also covers "range limit exceeded", so it is not wrong in every case.
  For a valid address in an existing, readable DB that is refused only because
  it is write-protected, `0x03` is the closer match.
- A CPU can also refuse the whole job at header level: error class/code
  `0x81/0x04` or `0x85` when PUT/GET is off, `0x83/0x04` on an S7-300
  ([PLC4X, 2026-08-16](https://www.mail-archive.com/commits@plc4x.apache.org/msg24099.html)).
  Connection-level access control is a different case from per-item write
  protection; the fixtures do not normalise one into the other.
- A real CPU sends `0x03`: a CPU 1214C DC/DC/DC (S7-1200, firmware V4.2) with
  DB 1 write-protected and PUT/GET enabled answers a python-snap7 write to
  DB1.DBB0 with item code `0x03` and no header error. The Wireshark capture was
  posted on [python-snap7#976](https://github.com/gijzelaerr/python-snap7/issues/976#issuecomment-6800464989);
  go-s7comm keeps it byte-identical in `testdata/captures/python-snap7/` and its
  `wire` and `server` tests pin it. So the `otfabric` image's `0x03` is what this
  CPU sends, and the references' `0x0A` is not. An S7-300, S7-400 or S7-1500
  answering this case is not recorded yet. The clarification questions to
  [python-snap7](https://github.com/gijzelaerr/python-snap7/issues/976),
  [Snap7 (SCADACS)](https://github.com/SCADACS/snap7/issues/26) and
  [Apache PLC4X](https://github.com/apache/plc4x/discussions/2850) are tracked in
  [otfabric/s7comm-interop#19](https://github.com/otfabric/s7comm-interop/issues/19).

## S7comm-plus

Two references, both servers and clients: s7comm-java 0.2.2 and s7commplus-python
0.11.0. TLS only.

**What this is evidence for.** Two programs agree. Neither is a controller, and they
are not independent of each other:

| Class | What |
| --- | --- |
| Shared, by their own word | The Java libraries name HarpoS7 and s7commplus-python for "some understanding of the S7comm-plus protocol, and some data". s7commplus-python has a port of HarpoS7 and dictionaries of S7CommPlusDriver. Both have the same 25 CPU keys, for sessions without TLS, which this suite does not use |
| Likely their own | The code for TLS, objects and values: other languages, other structure, and the differences below |
| Unknown | What either took from S7CommPlusDriver or from Wireshark's dissector without naming it |
| Already tested against each other | monindo tested its client and its server for S7comm-plus against s7commplus-python on 2026-12-30, and every check passed (`docs/reference/compatibility.md` of [the client](https://github.com/monindo/s7comm-java-client/blob/de97b97183e895ef9d96cb96c2e98899b9c3853e/docs/reference/compatibility.md) and [the server](https://github.com/monindo/s7comm-java-server/blob/db2ae8efe70270737a3b58807827f77f26b648c6/docs/reference/compatibility.md)). So the passes between the two partly repeat what was done there |

A pass says that a client works with that server. It does not say that a CPU answers
in the same way. Nothing here was run against a controller. For [writes](#writes), the
form of the replies was compared with recordings of one CPU, made by others.

**The matrix.** In each row a pass has the same weight: two programs with shared sources
agree.

| Feature | java client, java server | java client, plus-python server | plus-python client, java server | plus-python client, plus-python server | Shared sources | Recorded from a CPU |
| --- | --- | --- | --- | --- | --- | --- |
| Session, blocks, types, reads | pass | pass | pass | pass | yes | the types of `recorded-structures` only |
| Write of Bool, integers, bit strings, Real, LReal | pass | pass | pass | pass | yes | no |
| Write of Time, LTime | pass | no such type | pass | no such type | yes | no |
| Write of an element or a member | pass | pass, replayed types | pass | pass, replayed types | yes, and in `write-structures-replayed` one is the source of the other | no |
| Write to a value that is not listed: refused | pass | pass | pass | pass | no: each server has a list of this harness | no |
| Write of another type: refused | the client sends none | the client sends none | pass | known difference | yes | yes: error -2 |
| Write with a wrong checksum: refused | the client sends none | the client sends none | pass | known difference | yes | no |
| NaN and infinity: the client refuses | pass | pass | known difference | known difference | no | no |
| The answer never comes | pass | pass | pass | pass | no: made by the adapters | no |
| The connection ends after a write | the server cannot | pass | the server cannot | pass | no: made by the adapters | no |

**Known differences** ([tests/known-plus-differences.tsv](../tests/known-plus-differences.tsv)):

| Case | java | plus-python |
| --- | --- | --- |
| One type asked for by its number | The server refuses it (`0x8020AB001992FFF4`) and answers for all types together. Its client never asks for one | The server answers, and its source says that CPUs do. No public recording of such a request is known to us, so this stays open |
| Access level 4 without a password | The list of blocks is refused | The level is reported, and nothing is refused. We have no evidence from a CPU for either, so this stays open |
| A session without TLS | The connection is closed, and the library logs that it refused a client without TLS | Answered |
| Name of a tag in the markers | `Alarm` | The client says `MArea.Alarm`; the values are the same |
| A wrong checksum of the symbol in a write | Refused (`0x8020AB001992FFEF`, error -17) | The server reads it and does not compare it, and stores the value. What a CPU does is reported by others and not recorded, so this stays open |
| A value of another type in a write | Refused (`0x8020AB001992FFFE`, error -2) | The server compares the length only: a DWord is stored in a Real. Another length is refused with its one error, `0x8104`. Recorded replies of a CPU refuse a wrong type with error -2, also for a type of the same length |
| NaN and the infinities | The client refuses them, unless the application permits it | The client sends them, and its source says that a PLC stores them |

### Writes

The tests of s7commplus-python have [five replies to writes](https://github.com/gijzelaerr/s7commplus-python/blob/d8dd2a1546e5238cee3a6fbd71e2dea9536b0ec0/tests/test_s7_unit.py#L571) from a CPU 1512C-1 PN with
firmware V2.9, recorded by others over TLS. Each request had two or three items, and a bad one had
a wrong type. On 2027-01-02 we sent requests of the same form to both servers and
compared the octets. The fixtures write one value at a time, so this is no test of `make plus-interop`:

| | The recorded CPU | java server | plus-python server |
| --- | --- | --- | --- |
| Every item good | return value 0, no list | the same | the same |
| One or more items refused, return value | not 0: `0x202C800000E50013` | not 0: `0x20278000009A0013`. The low 16 bits, 19, are the same | **0**, although items were refused |
| List of the refused items | number from 1 and an error, then 0 | the same form | the same form |
| Error of an item with a wrong type | `0x800989001176FFFE`: -2 | `0x8020AB001992FFFE`: -2 | `0x8104`, for every reason |
| The good items beside a bad one | no error is listed for them | no error is listed, and they are written | no error is listed, and they are written |
| Wrong type of the same length | refused | refused | stored |

So a client that looks at the return value only takes a refused write on the
plus-python server for a success. Neither server has the high bits of the recorded CPU.
Nothing is recorded, to our knowledge, for a value that may not be written, for a wrong checksum
and for a name that is gone. The errors of the Java server for these (-100, -17, and
`0xFF01` in the low bits) are its own word.

**What a server adds for this harness.** Both servers refuse what the fixture does not
list with what their library has for it: the access policy and the write handler in Java, and a
subclass of the emulator in Python, because that library has a switch for a whole block
only ([ADR 0007](adr/0007-s7commplus-suite.md#addition-of-2027-01-02-writes)). The two
faults are ours as well.

**What no fixture can do yet,** because neither library has a way to it: an answer with
the number of another request, half an answer, and a refusal without a list of items. A
consumer needs a simulated server of its own for these. An answer that comes after the
client stopped waiting is possible with both, and has no fixture yet.

**Not in a fixture, because the servers differ or one cannot do it:**

| Case | java | plus-python |
| --- | --- | --- |
| Type number of Char in a value | USInt | Byte |
| Access levels | 0 and 4 | any |
| Integrity value of a reply | computed, and a wrong one in a request is refused | 0, not checked |
| Arrays and structures | declared | replayed from a recording only |
| Array of texts, the two numbers of its type | the length and 0. Recorded CPUs send the length and the size in bytes (8 and 10 for `String[8]`). The clients of both references read the first only | no declaration |
| A whole array as one item | refused (`0x8020AB001992FF01`): one element at a time | not answered |
| Text of the device | `1;6ES7 512-1DK01-0AB0;V2.9` | a blank before `;V2.9` |
| TLS | 1.2 and 1.3 | 1.2 and later, its own list of ciphers |
