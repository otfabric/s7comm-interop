# s7comm-interop Java adapter

Server and client on the unmodified s7comm-java libraries of monindo
([server](https://github.com/monindo/s7comm-java-server),
[client](https://github.com/monindo/s7comm-java-client),
[common](https://github.com/monindo/s7comm-java-common)), version 0.2.2, for
classic S7comm and for S7comm-plus over TLS.

**Not published.** Build it with `make java`; the reason is in
[ADR 0007](../../docs/adr/0007-s7commplus-suite.md). The build fetches the three
commits of [versions.yaml](../../versions.yaml) and compiles them with `javac`.

**Licence:** this directory is under AGPL-3.0-only ([LICENSE](LICENSE)), as the
libraries are. The rest of the repository is under MIT. The image has the licences
under `/licenses` and every source under `/usr/src`.

## Contract

The [container contract](../../docs/CONTAINER_CONTRACT.md), with the variables of
the other images. The format of the fixture chooses the suite: a compiled fixture
gives a classic server, one of `fixtures/s7commplus/` a server for S7comm-plus.

| File | What it does |
| --- | --- |
| `Main`, `About` | Commands, capabilities, log |
| `Server` | A fixture on the library's server |
| `Client` | The classic client operations |
| `PlusClient` | `client plus-run-fixture`. It writes to this machine only |
| `Values`, `Json` | Values of a fixture, JSON |
| `s7comm-interop-java` | Starts Java. Gives `CAP_NET_BIND_SERVICE` to a server only |

S7comm-plus writes go to the values that a fixture lists
([contract](../../docs/CONTAINER_CONTRACT.md#writes)), with the access policy and the write
handler of the library. The client is built with `allowUncheckedWrites`: without it the
library does not write an element of an array or a member of a structure, because it does not
know their checksum.

The adapter builds no PDU. Its own tests (`test/`) run in the image build.

```bash
make smoke-java                          # both contract tests
scripts/interop.sh native java           # the classic fixtures
scripts/interop-clients.sh native java   # as a client
make plus-interop                        # S7comm-plus
```

What differs from the other references:
[COMPATIBILITY.md](../../docs/COMPATIBILITY.md).
