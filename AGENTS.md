# AGENTS.md — s7comm-interop

## What this is

Deterministic, fixture-driven S7 servers and clients in independent implementations, used as black-box oracles by S7 software such as go-s7comm. Snap7 and python-snap7 are published. `java` (classic and S7comm-plus) and `plus-python` (S7comm-plus) are built locally and not published (docs/adr/0007). `own/go-s7comm/` puts our own go-s7comm server behind the same contract (`s7comm-interop-otfabric`); it is not an independent implementation. Profile: **interoperability**.

## Organisation standards

This repository follows **otfabric/engineering policy 1.11**, profile **interoperability** (`.otfabric/policy.yaml`, mode `enforce`). Where this file and the organisation standards disagree, this file wins here — say so in your report.

## Where the truth lives

| Question | Source |
|---|---|
| Container environment, lifecycle, exit codes | docs/CONTAINER_CONTRACT.md |
| Pins (Snap7 revision, python-snap7, base image digests) | versions.yaml |
| Settled design decisions | docs/adr/ |
| What the repository must and must not do | REQUIREMENTS.md |
| Fixtures, case lists | docs/FIXTURES.md, fixtures/canonical, tests/cases.tsv |
| Known differences | tests/known-differences.tsv, tests/known-client-differences.tsv, tests/known-plus-differences.tsv, docs/COMPATIBILITY.md |
| Results that are unsupported, and operations that are refused, on purpose | tests/expected-unsupported.tsv, tests/expected-refusals.tsv |
| Capability tokens of each adapter | tests/capabilities.tsv, docs/CAPABILITIES.md |
| Capability tokens | docs/CAPABILITIES.md |
| Upstream constraints and classified differences | docs/COMPATIBILITY.md |
| Client API to fixture mapping | docs/go-s7comm-coverage.md |
| Our own stack image (otfabric, not a reference) | own/go-s7comm/README.md |

## Hard rules

1. Nothing floats: the Snap7 revision, the python-snap7 version and base images by digest. `make notices` must pass. The one exception is the otfabric image, which builds the latest go-s7comm release by design (ADR-0012 in otfabric/engineering) and is not part of a release.
2. Skips are never counted as passes; a capability a server lacks is an explicit `skip-unsupported`.
3. The python image must not load the native Snap7 library.
4. Never lower a gate, skip or delete tests to make CI pass.
5. The release tag equals `interop_version`.
6. A reference is its unmodified upstream. A patched build is never published as one, and a result with one always says so.
7. `java` and `plus-python` stay `published: false` until the maintainer decides otherwise. Nothing of their upstreams (keys, constants, dictionaries, code) is copied into this repository, except one recording under MIT with its licence beside it, `fixtures/s7commplus/recordings/types_structures.json`. The other recording there, `types_made_line.json`, was made here: it is the answer of `java` to a question about a block that we made up, so it is no evidence of a CPU. No adapter offers a password, a login or a session without TLS. S7comm-plus writes go only to a server of this harness and only to the values that its fixture lists in `writable`; no command has an option that names a value to write.

## Commands

| When you change… | Run |
|---|---|
| anything | `make ci` |
| fixtures | `make fixtures-check` |
| an adapter (`adapters/<name>/`) | `make images smoke` |
| behaviour across the two servers | `make interop documents` (Docker) |
| the client role | `make interop-clients` (Docker) |
| S7comm-plus (`fixtures/s7commplus`, `java`, `plus-python`) | `make plus-interop` (Docker) |
| the python server adapter | `make interop-stock` (Docker) |
| third-party components | `make notices` |
| `own/go-s7comm/` | `make -f own/go-s7comm/Makefile image smoke interop` (Docker) |

## Git and releases

Branches and PRs. Do not push to `main`, push tags or publish images unless the maintainer asks in the session.
