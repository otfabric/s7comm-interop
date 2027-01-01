#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Checks that the case lists agree with the fixtures.

    scripts/validate-fixtures.py

tests/cases.tsv must name every canonical fixture once, with the capability
tokens the fixture requires, and a compiled golden must exist for each.
tests/known-differences.tsv rows must name a listed fixture, an existing step and an
outcome interop-probe reports, with an http(s) evidence URL. The two lists of
the client role must name existing results and operations, and so must
tests/expected-unsupported.tsv, with one entry for a result at most. The fixtures
themselves are validated by fixturectl (make test, make fixtures-check).
"""

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTCOMES = {"success", "accepted", "address-out-of-range", "write-protected", "unsupported",
            "transport-failure", "protocol-failure"}


def rows(path):
    with open(path, encoding="utf-8") as fh:
        lines = [line for line in fh if line.strip() and not line.startswith("#")]
    return list(csv.reader(lines, delimiter="\t"))


def problems(root=ROOT):
    out = []
    fixtures = {}
    for p in sorted((root / "fixtures" / "canonical").glob("*.json")):
        doc = json.loads(p.read_text())
        fixtures[doc["id"]] = doc
    seen = set()
    for row in rows(root / "tests" / "cases.tsv"):
        if len(row) != 3:
            out.append("cases.tsv: %r: want 3 tab-separated columns" % row)
            continue
        fid, requires = row[0], row[1]
        if fid in seen:
            out.append("cases.tsv: %s listed twice" % fid)
        seen.add(fid)
        if fid not in fixtures:
            out.append("cases.tsv: %s is not a canonical fixture" % fid)
            continue
        if requires != ",".join(fixtures[fid].get("requires", [])):
            out.append("cases.tsv: %s requires %r, the fixture %r" % (fid, requires, ",".join(fixtures[fid].get("requires", []))))
        if not (root / "fixtures" / "compiled" / ("%s.compiled.json" % fid)).exists():
            out.append("cases.tsv: %s has no compiled golden" % fid)
    for fid in sorted(set(fixtures) - seen):
        out.append("cases.tsv: canonical fixture %s is not listed" % fid)
    for row in rows(root / "tests" / "known-differences.tsv"):
        if len(row) != 6:
            out.append("known-differences.tsv: %r: want 6 tab-separated columns" % row)
            continue
        adapter, fid, step, outcome, evidence, _ = row
        if fid not in seen:
            out.append("known-differences.tsv: %s: %s is not a case" % (adapter, fid))
        else:
            index, dot, item = step.partition(".")
            exps = fixtures[fid].get("expectations", [])
            if not index.isdigit() or int(index) >= len(exps):
                out.append("known-differences.tsv: %s %s: no step %s" % (adapter, fid, step))
            elif dot and (not item.isdigit() or int(item) >= len(exps[int(index)].get("items", []))):
                out.append("known-differences.tsv: %s %s: no item %s" % (adapter, fid, step))
            elif not dot and exps[int(index)].get("items"):
                out.append("known-differences.tsv: %s %s: step %s has items: list each item as %s.<item>" % (adapter, fid, step, step))
        if outcome not in OUTCOMES:
            out.append("known-differences.tsv: %s %s: unknown outcome %s" % (adapter, fid, outcome))
        if not evidence.startswith(("https://", "http://")):
            out.append("known-differences.tsv: %s %s: evidence is not a URL" % (adapter, fid))
    return out + client_problems(root, seen) + plus_problems(root) + expected_problems(root, seen)


def expected_problems(root, cases):
    """The list of the results that are unsupported on purpose."""
    out, seen = [], []
    name = "expected-unsupported.tsv"
    plus = {p.stem for p in (root / "fixtures" / "s7commplus").glob("*.json")}
    adapters = {p.name for p in (root / "adapters").iterdir()} | {"*"}
    for row in rows(root / "tests" / name):
        if len(row) != 3 or not all(row):
            out.append("%s: %r: want 3 tab-separated columns" % (name, row))
            continue
        parts = row[0].split(".")
        if len(parts) != 4 or parts[3] not in {"client": cases, "plus": plus}.get(parts[0], ()) or not set(parts[1:3]) <= adapters:
            out.append("%s: %s is not a result of an interop run" % (name, row[0]))
        for other in seen:
            if len(other) == len(parts) and all(a == b or "*" in (a, b) for a, b in zip(other, parts)):
                out.append("%s: %s and %s are for the same result" % (name, ".".join(other), row[0]))
        seen.append(parts)
    return out


def client_problems(root, cases):
    out = []
    operations = set()
    for row in rows(root / "tests" / "client-operations.tsv"):
        if len(row) != 3:
            out.append("client-operations.tsv: %r: want 3 tab-separated columns" % row)
        elif row[0] in operations:
            out.append("client-operations.tsv: %s listed twice" % row[0])
        else:
            operations.add(row[0])
    for row in rows(root / "tests" / "known-client-differences.tsv"):
        if len(row) != 6:
            out.append("known-client-differences.tsv: %r: want 6 tab-separated columns" % row)
            continue
        rid, evidence, reason = row[0], row[3], row[4]
        parts = rid.split(".")
        if not (len(parts) == 4 and parts[0] == "client" and parts[3] in cases
                or len(parts) in (3, 4) and parts[0] == "agreement" and parts[2] in operations):
            out.append("known-client-differences.tsv: %s is not a result of scripts/interop-clients.sh" % rid)
        if not evidence.startswith("https://"):
            out.append("known-client-differences.tsv: %s: evidence is not a URL" % rid)
        if not reason:
            out.append("known-client-differences.tsv: %s: no reason" % rid)
    return out


def plus_problems(root):
    """The fixtures of the S7comm-plus suite and the list of its known differences."""
    out, ids = [], set()
    folder = root / "fixtures" / "s7commplus"
    schema = json.loads((root / "fixtures" / "schema" / "plus-fixture.schema.json").read_text(encoding="utf-8"))
    for path in sorted(folder.glob("*.json")):
        fixture = json.loads(path.read_text(encoding="utf-8"))
        ids.add(path.stem)
        if fixture.get("id") != path.stem:
            out.append("s7commplus/%s: its id is %s" % (path.name, fixture.get("id")))
        out += ["s7commplus/%s: %s" % (path.name, e) for e in schema_errors(schema, fixture)]
        for block in fixture.get("server", {}).get("blocks", []):
            recorded = block.get("recordedType")
            if recorded and recorded["name"] not in json.loads((folder / recorded["file"]).read_text(encoding="utf-8")):
                out.append("s7commplus/%s: %s has no %s" % (path.name, recorded["file"], recorded["name"]))
    if not ids:
        out.append("s7commplus: no fixture")
    for row in rows(root / "tests" / "known-plus-differences.tsv"):
        if len(row) != 6:
            out.append("known-plus-differences.tsv: %r: want 6 tab-separated columns" % row)
            continue
        parts = row[0].split(".")
        if not (len(parts) == 4 and parts[0] == "plus" and parts[3] in ids
                or len(parts) == 3 and parts[0] == "plus-tls" and parts[2] == "without-tls"):
            out.append("known-plus-differences.tsv: %s is not a result of scripts/plus-interop.sh" % row[0])
        if not row[3].startswith("https://") or not row[4] or not row[5]:
            out.append("known-plus-differences.tsv: %s: no evidence, reason or note" % row[0])
    return out


def schema_errors(schema, doc):
    """Schema violations; empty without the jsonschema package."""
    try:
        import jsonschema
    except ImportError:
        return []
    found = jsonschema.Draft202012Validator(schema).iter_errors(doc)
    return ["%s: %s" % ("/".join(str(p) for p in e.absolute_path), e.message) for e in found]


def main():
    bad = problems()
    for p in bad:
        print("FAIL " + p, file=sys.stderr)
    if not bad:
        print("ok   the lists in tests/ agree with the fixtures")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
