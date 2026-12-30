#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check a document an adapter prints against its schema in schemas/.

    ... print-capabilities | scripts/check-document.py capabilities <adapter>

The document comes from stdin. Without the jsonschema package only the kind,
the schema version and the adapter's name are checked.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def errors(doc, kind, name=None):
    out = []
    if doc.get("document") != kind or str(doc.get("schemaVersion", "")).split(".")[0] != "1":
        out.append("not a %s 1.x document" % kind)
    if name is not None and doc.get("implementation", {}).get("name") != name:
        out.append("the implementation is not %r" % name)
    try:
        import jsonschema
    except ImportError:
        return out
    schema = json.loads((ROOT / "schemas" / ("%s-v1.schema.json" % kind)).read_text())
    found = jsonschema.Draft202012Validator(schema).iter_errors(doc)
    return out + ["%s: %s" % ("/".join(str(p) for p in e.absolute_path), e.message) for e in found]


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    bad = errors(json.load(sys.stdin), argv[0], argv[1])
    for e in bad:
        print("FAIL %s: %s" % (argv[0], e), file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
