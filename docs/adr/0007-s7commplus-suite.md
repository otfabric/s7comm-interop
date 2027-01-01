# ADR 0007: S7comm-plus is a suite of its own, with references that are not published

**Status:** proposed

## Context

S7-1200 and S7-1500 CPUs also speak S7comm-plus (protocol ID `0x72`): access by
name, over TLS. The harness had classic S7comm (`0x32`) only. Two open projects
have both a server and a client for S7comm-plus over TLS: s7commplus-python and
the s7comm-java libraries. The Java libraries speak classic S7comm too.

Both come with data that others extracted from products of Siemens: public keys
of CPUs and constants of a cipher, for sessions without TLS. s7commplus-python
also has dictionaries under LGPL-3.0-or-later, and the Java libraries are under
AGPL-3.0-only.

## Decision

- **A suite of its own.** S7comm-plus has its own fixtures
  (`fixtures/s7commplus/`), capability tokens (`plus.*`), client operation and
  result document. Nothing of it changes a classic fixture, token or result.
- **One image for one implementation.** `s7comm-interop-java` serves both
  suites and the format of the fixture chooses. `s7comm-interop-plus-python` is
  not `s7comm-interop-python`: that is python-snap7, another library.
- **Built where the tests run, not published** (`published: false`). The build
  takes the two projects from pinned commits and hashes, unmodified. No key,
  constant, dictionary or code of them is in this repository. One file is:
  `fixtures/s7commplus/recordings/types_structures.json`, a recording of types from
  the tests of s7commplus-python, under its MIT licence, which is beside it.
- **TLS only.** No adapter offers a password, a login or the older session keys.
  A client needs the SHA-256 of the server's certificate and refuses another.
- **A client reports and the harness judges**, as in ADR 0006. What a library
  cannot do is `unsupported`. A refusal by a server is a failure, and only an
  exact row in `tests/known-plus-differences.tsv` makes it a known difference.
- **A capability that disappears fails the run.** `client-unsupported` is a failure
  when the client declares the token of that step, and
  `tests/expected-unsupported.tsv` lists every result that may be `unsupported`.
  The classic client suite follows the same list.
- **The adapter of the AGPL libraries is under the AGPL** (`adapters/java/LICENSE`)
  and runs in a container of its own. Nothing else here links to it.

## Consequences

- The evidence for S7comm-plus is weaker than for classic S7comm. Both
  references are software, no controller, and they share sources: the Java
  libraries name HarpoS7 and s7commplus-python, and s7commplus-python has code of
  HarpoS7 and data of S7CommPlusDriver. Where they agree, they may repeat one
  reading of the protocol ([COMPATIBILITY.md](../COMPATIBILITY.md#s7comm-plus)).
  The author of the Java libraries also tested them against s7commplus-python, so
  the passes between the two partly repeat that work.
- A consumer cannot pull these images. It builds them from a checkout.
- To publish one is a separate decision. It needs an answer about the extracted
  data, and for the Java image the AGPL's offer of the source of that exact build.
- The contract moves to 1.3. Everything in it is an addition.
