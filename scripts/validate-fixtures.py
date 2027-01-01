#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Checks that the case lists agree with the fixtures.

    scripts/validate-fixtures.py

tests/cases.tsv must name every canonical fixture once, with the capability
tokens the fixture requires, and a compiled golden must exist for each.
tests/known-differences.tsv rows must name a listed fixture, an existing step and an
outcome interop-probe reports, with an http(s) evidence URL. The two lists of
the client role must name existing results and operations, and so must
tests/expected-unsupported.tsv and tests/expected-refusals.tsv, with one entry for a
result at most and only adapters that the suite runs. tests/plus-cases.tsv must name
every fixture of fixtures/s7commplus once, with its tokens. The fixtures themselves are validated by fixturectl (make test, make fixtures-check).
"""

import csv
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("client_results", ROOT / "scripts" / "client-results.py")
client_results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client_results)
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
    return (out + client_problems(root, seen) + plus_problems(root) + plus_case_problems(root)
            + expected_problems(root, seen) + refusal_problems(root))


def strangers(pattern):
    """The adapters of a result ID that the suite does not run as that, and the suites that do not exist."""
    suite, *roles = client_results.named(pattern)
    if suite not in client_results.SUITES:
        return [suite]
    return [n for names, every in zip(roles, client_results.SUITES[suite]) for n in names if n not in (*every, "*")]


def overlaps(one, other):
    return len(one) == len(other) and all(a == b or "*" in (a, b) for a, b in zip(one, other))


def plus_case_problems(root):
    out, seen = [], {}
    fixtures = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (root / "fixtures" / "s7commplus").glob("*.json")}
    for row in rows(root / "tests" / "plus-cases.tsv"):
        if len(row) != 3 or row[0] in seen:
            out.append("plus-cases.tsv: %r: want 3 tab-separated columns, and each fixture once" % row)
            continue
        seen[row[0]] = row[1]
        if row[0] not in fixtures:
            out.append("plus-cases.tsv: %s is not a fixture of fixtures/s7commplus" % row[0])
        elif row[1] != ",".join(fixtures[row[0]]["requires"]):
            out.append("plus-cases.tsv: %s requires %r, the fixture %r" % (row[0], row[1], ",".join(fixtures[row[0]]["requires"])))
    return out + ["plus-cases.tsv: %s is not listed" % f for f in sorted(set(fixtures) - set(seen))]


def refusal_problems(root):
    """The list of the operations that no client has a success for."""
    out, seen = [], []
    name = "expected-refusals.tsv"
    operations = {row[0] for row in rows(root / "tests" / "client-operations.tsv")}
    for row in rows(root / "tests" / name):
        if len(row) != 4 or not all(row):
            out.append("%s: %r: want 4 tab-separated columns" % (name, row))
            continue
        if row[0] not in operations or strangers("agreement.%s.%s" % (row[1], row[0])):
            out.append("%s: no suite asks %s for %s" % (name, row[1], row[0]))
        if row[2] not in ("refused", "protocol-failure"):
            out.append("%s: %s %s: %s is not an answer that a server gives" % (name, row[0], row[1], row[2]))
        if any(overlaps(row[:2], other) for other in seen):
            out.append("%s: %s %s is listed twice" % (name, row[0], row[1]))
        seen.append(row[:2])
    return out


def expected_problems(root, cases):
    """The list of the results that are unsupported on purpose."""
    out, seen = [], []
    name = "expected-unsupported.tsv"
    cases = {"client": cases, "plus": {p.stem for p in (root / "fixtures" / "s7commplus").glob("*.json")},
             "agreement": {row[0] for row in rows(root / "tests" / "client-operations.tsv")}}
    for row in rows(root / "tests" / name):
        if len(row) != 3 or not all(row):
            out.append("%s: %r: want 3 tab-separated columns" % (name, row))
            continue
        parts = row[0].split(".")
        last = parts[2:3] if parts[0] == "agreement" else parts[3:4]
        if (len(parts) not in ((3, 4) if parts[0] == "agreement" else (4,)) or not set(last) <= set(cases.get(parts[0], ()))
                or strangers(row[0])):
            out.append("%s: %s is not a result of an interop run" % (name, row[0]))
        for other in seen:
            if overlaps(other, parts):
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
        elif strangers(rid):
            out.append("known-client-differences.tsv: %s: the suite does not run %s" % (rid, ", ".join(strangers(rid))))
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
        elif strangers(row[0] if parts[0] == "plus" else "plus.*.%s.x" % parts[1]):
            out.append("known-plus-differences.tsv: %s: the suite does not run such an adapter" % row[0])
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
