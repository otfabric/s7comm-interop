# Third-party notices

This file lists third-party software incorporated into `s7comm-interop`
images and tooling. It must remain present before any published release.

## Snap7 (native server image)

| Field | Value |
| --- | --- |
| Component | Snap7 |
| Source | https://github.com/davenardella/snap7 |
| Pin | `30f37da3114024a71ba93f7fd855c680b97a406f` (see `versions.yaml`) |
| License | LGPL-3.0-or-later |
| Used by | `ghcr.io/otfabric/s7comm-interop-native` (dynamically linked `libsnap7.so`) |

The LGPL-3.0 text, and the GPL-3.0 text it supplements, are in
[licenses/](licenses/). The LGPL-3.0 text is copied into the native runtime image at
`/usr/share/doc/snap7/lgpl-3.0.txt`. Corresponding upstream notices (`lgpl-3.0.txt`,
`gpl.txt`) ship in the pinned Snap7 source tree.

Snap7 is free software: you can redistribute it and/or modify it under the terms
of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

## go-s7comm, go-cotp, go-tpkt (otfabric image)

| Field | Value |
| --- | --- |
| Components | go-s7comm, go-cotp, go-tpkt (OT Fabric) and the Go standard library |
| Source | https://github.com/otfabric/go-s7comm (and its dependencies) |
| Pin | none: the latest go-s7comm release when the image is built; the image reports it (`version`) |
| License | MIT (OT Fabric modules), BSD-3-Clause (Go) |
| Used by | `ghcr.io/otfabric/s7comm-interop-otfabric` (statically linked) |

The image carries every bundled module's licence under `/licenses`, with
`/licenses/BUNDLED-MODULES.txt` listing the module versions.

## python-snap7 (Python server image)

| Field | Value |
| --- | --- |
| Component | python-snap7 |
| Source | https://github.com/gijzelaerr/python-snap7 |
| Pin | `3.9.1` (see `versions.yaml`) |
| License | MIT |
| Used by | `ghcr.io/otfabric/s7comm-interop-python` (pure-Python; no native `libsnap7`) |

Copyright (c) 2013 Gijs Molenaar, Stephan Preeker

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## s7comm-java (java image, built locally and not published)

| Field | Value |
| --- | --- |
| Components | s7comm-java-server, s7comm-java-client, s7comm-java-common 0.2.2 |
| Source | https://github.com/monindo/s7comm-java-server, `-client`, `-common` |
| Pins | `db2ae8efe70270737a3b58807827f77f26b648c6`, `de97b97183e895ef9d96cb96c2e98899b9c3853e`, `3c54633aa0893e92bdd2dd0f8a760b3301f5801e` |
| License | AGPL-3.0-only, Copyright (C) 2026 Arnaud Rolly |
| Used by | `s7comm-interop-java:local`, unmodified |

The adapter that links to them, `adapters/java/`, is under AGPL-3.0-only too
([LICENSE](adapters/java/LICENSE)). The image has the licence and the NOTICE of each
library under `/licenses`, and the source of all of it under `/usr/src`. Who gives
the image to others has to meet the AGPL for that exact build.

Its NOTICE names two sources for S7comm-plus, both MIT: HarpoS7 (Copyright (c) 2024
bonk, https://github.com/bonk-dev/HarpoS7) and s7commplus-python (Copyright (c) 2013
Gijs Molenaar, Stephan Preeker). `common` has public keys of CPUs and constants of a
cipher, which HarpoS7 has as well.

## s7commplus-python (plus-python image, built locally and not published)

| Field | Value |
| --- | --- |
| Component | s7commplus |
| Source | https://github.com/gijzelaerr/s7commplus-python |
| Pin | `0.11.0`, the wheel of PyPI by its hash; tag v0.11.0 is `d8dd2a1546e5238cee3a6fbd71e2dea9536b0ec0` |
| License | MIT, Copyright (c) 2013 Gijs Molenaar, Stephan Preeker |
| Used by | `s7comm-interop-plus-python:local`, unmodified |

The wheel contains work of others, whose texts the image has under `/licenses`:

| Part | Source | License |
| --- | --- | --- |
| `v1_session_key`, with public keys of CPUs | HarpoS7, https://github.com/bonk-dev/HarpoS7 | MIT, Copyright (c) 2024 bonk |
| `zlib_dicts`, 19 dictionaries | S7CommPlusDriver, https://github.com/thomas-v2/S7CommPlusDriver | LGPL-3.0-or-later, Copyright (C) 2023 Thomas Wiens |

Its dependencies in the image: cryptography 51.0.1 (Apache-2.0 OR BSD-3-Clause), cffi
2.1.1 (MIT-0) and pycparser 3.12 (BSD-3-Clause).

`fixtures/s7commplus/recordings/types_structures.json` is a recording from the tests
of s7commplus-python, commit `f5431f5d08f5a238440b96339bb808d82dfb2129`, under its MIT
licence, which is beside it. `types_made_line.json` in the same folder is not from
there: it was made here, and is the answer of s7comm-java-server 0.2.2 to a request for
the types of a block that we made up (`fixtures/s7commplus/write-structures.json`).

## Base container images

Pinned by digest in `versions.yaml` and Dockerfiles:

- `debian:bookworm-slim` — Debian Free Software Guidelines; see
  https://www.debian.org/legal/licenses/
- `python:3.12-slim-bookworm`, `python:3.13-slim` — Python Software Foundation License / Debian base
- `eclipse-temurin:21-jdk-noble` (build only), `eclipse-temurin:21-jre-noble` — OpenJDK, GPL-2.0-only with Classpath exception; the texts are in the image under `/opt/java/openjdk/legal`. Ubuntu base

## Go module dependencies

Go tooling (`fixturectl`, `interop-probe`) vendors dependency license metadata
via generated SBOMs under `dist/sbom/` (`make sbom`). Notable direct dependency:

| Module | License |
| --- | --- |
| `github.com/santhosh-tekuri/jsonschema/v6` | Apache-2.0 |

## Exclusions

This repository does **not** redistribute Siemens proprietary software, firmware,
TIA Portal assets, or copyrighted standards text.
