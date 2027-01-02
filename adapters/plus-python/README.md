# s7comm-interop s7commplus-python adapter

The emulator and the client of
[s7commplus-python](https://github.com/gijzelaerr/s7commplus-python) 0.11.0,
unmodified, for S7comm-plus over TLS. Classic S7comm is the
[python adapter](../python/README.md), which has python-snap7, another library.

**Not published.** Build it with `make plus-python`; the reason is in
[ADR 0007](../../docs/adr/0007-s7commplus-suite.md). pip takes the wheels of
[requirements.txt](requirements.txt), each pinned by its hash.

## Contract

The [container contract](../../docs/CONTAINER_CONTRACT.md), with the variables of
the other images and a fixture of `fixtures/s7commplus/`. The client needs a
writable `/tmp`: the library writes the secrets of its TLS session to a temporary
file and reads them back.

| File | What it does |
| --- | --- |
| `main`, `about`, `capability` | Commands, capabilities, log, port 102 |
| `fixture` | The layout of a declared block: the library takes offsets, not declarations |
| `server` | A fixture on the library's emulator, with a new certificate at each start |
| `client` | `client plus-run-fixture`. It writes to this machine only |

The emulator cannot declare arrays and structures. It can replay recorded types,
which the fixtures `recorded-structures`, `write-recorded-structures` and
`write-structures-replayed` use.

Writes go to the values that a fixture lists
([contract](../../docs/CONTAINER_CONTRACT.md#writes)). The library can make a whole block
read-only and no single value, so `server` has a subclass of the emulator that looks at the
list first. It overrides `_write_address`, which is not public: the adapter refuses to start
when a new version of the library does not have it. The library itself is unchanged.

## Local checks

`make python-test` from the root, or here:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt && pip install -e .
ruff check . && mypy && pytest
```
