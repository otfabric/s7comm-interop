#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Turn the documents of scripts/interop-clients.sh into interop-result-v1.

    scripts/client-results.py <reports dir> <started> <reproduce command>
        <adapter>=<image>,... [--clients <adapter>,...] [--servers <adapter>,...] <fixture>...

Without --clients and --servers every adapter is both. Results, with <client>
and <server> the adapter names:

  client.<client>.<server>.<fixture>   what the client saw, judged by
                                       interop-probe against the fixture
  agreement.<server>.<operation>       the first two clients saw the same in
                                       the answers of one server
  agreement.<server>.<operation>.<a>-<b>
                                       the same for each other pair of clients

The agreement compares outcomes and, of a success, the fields every client
reports. It is evidence for the decoding of the clients, not of the values a
server makes up. A failure listed in tests/known-client-differences.tsv, with
exactly that reason, is a known difference; an entry that no longer
reproduces fails the run. Without operations (one fixture) nothing is compared.

What the library of a client has no way to do is unsupported, when the client does
not declare every token that the fixture requires (<client>.capabilities.json, its
`print-capabilities`), and when tests/expected-unsupported.tsv lists that result
with exactly that reason. Any other unsupported result is a failure, and so is a
listed one that is no longer unsupported. In the same way tests/expected-refusals.tsv
lists the operations that no client has a success for.

A run also fails when an adapter declares other tokens than tests/capabilities.tsv
says, and, without FIXTURE, when a row of these lists is for its adapters and matches
no result. Both are results of their own, which only a failing run has:
capabilities.<adapter>, and the ID of the row with "any" for "*".
"""

import csv
import importlib.util
import itertools
import json
import sys
from pathlib import Path

import interop_result

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("report_to_results", ROOT / "scripts" / "report-to-results.py")
report_to_results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report_to_results)
spec = importlib.util.spec_from_file_location("check_document", ROOT / "scripts" / "check-document.py")
check_document = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_document)


EXPECTED = ROOT / "tests" / "expected-unsupported.tsv"
REFUSALS = ROOT / "tests" / "expected-refusals.tsv"
# The clients and the servers of each suite. Nobody would look at a row for another one.
SUITES = {"client": (("native", "python", "java"), ("native", "python", "java", "otfabric")),
          "plus": (("java", "plus-python"), ("java", "plus-python"))}


def rows(path):
    with open(path, encoding="utf-8") as fh:
        lines = [line for line in fh if line.strip() and not line.startswith("#")]
    return list(csv.reader(lines, delimiter="\t", quoting=csv.QUOTE_NONE))


def load_known(path):
    out = {}
    for rid, scope, upstream, evidence, reason, note in rows(path):
        out[rid] = {"id": rid, "scope": scope, "upstream": upstream, "evidence": evidence,
                    "reason": reason, "note": note, "reproduced": False}
    return out


def load_expected(path):
    """The results that are unsupported on purpose: a pattern of IDs -> the reason."""
    return {pattern: reason for pattern, reason, _ in rows(path)}


def load_refusals(path):
    """The operations that no client has a success for: (operation, server) -> the outcome."""
    return {(operation, server): seen for operation, server, seen, _ in rows(path)}


def matches(pattern, rid):
    """A "*" in a pattern stands for every adapter."""
    wanted, parts = pattern.split("."), rid.split(".")
    return len(wanted) == len(parts) and all(w in ("*", p) for w, p in zip(wanted, parts))


def expectation(expected, rid):
    """(pattern, reason) for a result, or None."""
    return next((e for e in expected.items() if matches(e[0], rid)), None)


def named(pattern):
    """(suite, clients, servers) that a pattern of result IDs names. Without a pair, an agreement names no client."""
    suite, *names = pattern.split(".")
    if suite == "agreement":
        return "client", names[2].split("-") if len(names) > 2 else [], names[:1]
    return suite, names[:1], names[1:2]


def unmatched(patterns, source, suite, clients, servers, results):
    """A failing result for each pattern that is for the adapters of this whole run, and has no result."""
    out = []
    for pattern in patterns:
        of, *roles = named(pattern)
        # An adapter of the suite that is not in this run is no mistake. One that the suite never has is.
        absent = any(n in every and n not in ran for ns, every, ran in zip(roles, SUITES[suite], (clients, servers)) for n in ns)
        if pattern.startswith("agreement.") and len(clients) < 2 or of != suite or absent:
            continue
        if not any(matches(pattern, r["id"]) for r in results):
            out.append({"id": pattern.replace("*", "any"), "suite": "lists", "feature": source.stem, "durationMs": 0,
                        "roles": {"list": source.name}, "outcome": "fail",
                        "reason": "%s lists %s, and this run has no such result" % (source.name, pattern)})
    return out


def capability_results(reports, adapters):
    """A failing result for each adapter that declares something else than tests/capabilities.tsv says."""
    out = []
    for adapter in adapters:
        doc = load(Path(reports) / (adapter + ".capabilities.json"))
        bad = ["it printed none"] if doc is None else check_document.errors(doc, "capabilities", adapter)
        if bad:
            out.append({"id": "capabilities." + adapter, "suite": "lists", "feature": "capabilities", "durationMs": 0,
                        "roles": {"adapter": adapter}, "outcome": "fail", "reason": "; ".join(bad)[:600],
                        "evidence": ["%s/%s.capabilities.json" % (reports, adapter)]})
    return out


def hold_to(expected, results):
    """An unsupported result is no failure only where it is expected, and it must stay so."""
    for res in results:
        entry = expectation(expected, res["id"])
        if res["outcome"] == "unsupported":
            if entry is None:
                res.update(outcome="fail", reason="unsupported, which %s does not list: %s" % (EXPECTED.name, res["reason"]))
            elif entry[1] != res["reason"]:
                res.update(outcome="fail", reason="unsupported for another reason than %s lists: %s" % (EXPECTED.name, res["reason"]))
        elif entry and res["outcome"] in ("pass", "known-difference"):
            res.pop("waiver", None)
            res.update(outcome="fail", reason="no longer unsupported: change the entry %s of %s" % (entry[0], EXPECTED.name))


def load(path):
    """A JSON document, or None when the client or the judge left none."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def invalid(path, client):
    """Why the client's document is not a valid client-result, or None."""
    doc = load(path)
    if doc is None:
        return "the client left no document"
    bad = check_document.errors(doc, "client-result", client)
    return "invalid client-result: " + "; ".join(bad)[:300] if bad else None


def fixture_result(reports, client, server, fixture):
    capabilities = load(Path(reports) / (client + ".capabilities.json"))
    res = {"id": "client.%s.%s.%s" % (client, server, fixture), "suite": "client", "feature": fixture, "durationMs": 0,
           "roles": {"client": client, "server": server},
           "evidence": ["%s/%s-%s/%s.json" % (reports, client, server, fixture)]}
    judged = load(Path(reports) / ("%s-%s" % (client, server)) / (fixture + ".judged"))
    bad = invalid(Path(reports) / ("%s-%s" % (client, server)) / (fixture + ".json"), client)
    if bad or judged is None or capabilities is None:
        res.update(outcome="infra-error", reason=bad or ("interop-probe left no judgement" if judged is None else
                                                         "the client did not print its capabilities"))
    elif judged["status"] == "unsupported" and not requires(fixture) - set(capabilities["client"]):
        res.update(outcome="fail", reason="the client declares every token of the fixture, and says client-unsupported: "
                   + judged["reason"])
    else:
        res["outcome"] = {"pass": "pass", "fail": "fail", "unsupported": "unsupported"}[judged["status"]]
        if res["outcome"] != "pass":
            res["reason"] = judged["reason"]
    return res


def requires(fixture):
    return set(json.loads((ROOT / "fixtures" / "canonical" / (fixture + ".json")).read_text(encoding="utf-8"))["requires"])


def trimmed(value):
    """Strings without trailing blanks: S7 pads them, and only one client trims."""
    return value.rstrip() if isinstance(value, str) else value


def differences(docs):
    """What the clients disagree on; docs maps a client to its document."""
    outcomes = {c: d["outcome"] for c, d in docs.items()}
    if len(set(outcomes.values())) > 1:
        return ["outcome: " + ", ".join("%s %s" % kv for kv in sorted(outcomes.items()))]
    if set(outcomes.values()) != {"success"}:
        return []
    common = set.intersection(*(set(d["result"]) for d in docs.values()))
    out = []
    for field in sorted(common):
        values = {c: trimmed(d["result"][field]) for c, d in docs.items()}
        if any(v != next(iter(values.values())) for v in values.values()):
            out.append("%s: %s" % (field, ", ".join("%s %s" % (c, json.dumps(v)) for c, v in sorted(values.items()))))
    return out


def agreement_result(reports, clients, server, operation, suffix="", refusals=None):
    res = {"id": "agreement.%s.%s%s" % (server, operation, suffix), "suite": "agreement", "feature": operation, "durationMs": 0,
           "roles": dict({"client-%s" % "abcdefgh"[i]: c for i, c in enumerate(clients)}, server=server),
           "evidence": ["%s/%s-%s/op-%s.json" % (reports, c, server, operation) for c in clients]}
    paths = {c: Path(reports) / ("%s-%s" % (c, server)) / ("op-%s.json" % operation) for c in clients}
    bad = [b for b in (invalid(p, c) for c, p in paths.items()) if b]
    if bad:
        res.update(outcome="infra-error", reason="; ".join(bad))
        return res
    docs = {c: load(p) for c, p in paths.items()}
    missing = [c for c, d in docs.items() if d["outcome"] in ("transport-failure", "timeout")]
    if missing:
        res.update(outcome="infra-error", reason="no answer seen by " + ", ".join(missing))
        return res
    unable = [c for c, d in docs.items() if d["outcome"] == "client-unsupported"]
    if unable:
        # Two clients that cannot ask do not agree on anything.
        declares = [c for c in unable if docs[c]["operation"] in
                    (load(Path(reports) / (c + ".capabilities.json")) or {}).get("clientOperations", ())]
        if declares:
            res.update(outcome="fail", reason="declares %s in clientOperations, and says client-unsupported: %s"
                       % (docs[declares[0]]["operation"], ", ".join(declares)))
        else:
            res.update(outcome="unsupported", reason="no way to ask: " + ", ".join(unable))
        return res
    reasons = differences(docs) or together(docs, server, operation, refusals or {})
    res["outcome"] = "fail" if reasons else "pass"
    if reasons:
        res["reason"] = "; ".join(reasons)
    return res


def together(docs, server, operation, refusals):
    """What is wrong although the clients agree: they may all see that the server lost a service."""
    seen = next(iter(docs.values()))["outcome"]
    key = next((k for k in ((operation, server), (operation, "*")) if k in refusals), None)
    want = refusals.get(key, "success")
    if seen != want:
        listed = "%s does not list that" % REFUSALS.name if key is None else "%s lists %s for it" % (REFUSALS.name, want)
        return ["every client sees %s, and %s" % (seen, listed)]
    if seen == "success" and not set.intersection(*(set(d["result"]) for d in docs.values())):
        return ["the clients report no field that both have"]
    return []


def convert(reports, started, reproduce, images, fixtures, operations, known, run=None, clients=None, servers=None, expected=None,
            refusals=None):
    clients, servers = clients or list(images), servers or list(images)
    results = [fixture_result(reports, c, s, f) for s in servers for c in clients for f in fixtures]
    for pair in itertools.combinations(clients, 2):
        suffix = "" if list(pair) == clients[:2] else ".%s-%s" % pair
        results += [agreement_result(reports, pair, s, o, suffix, refusals) for s in servers for o in operations]
    results += capability_results(reports, clients)
    if operations:  # the whole suite
        results += unmatched(expected or {}, EXPECTED, "client", clients, servers, results)
        results += unmatched(["agreement.%s.%s" % (s, o) for o, s in refusals or {}], REFUSALS, "client", clients, servers, results)
    return finish(results, started, reproduce, images, known, expected or {}, run)


def finish(results, started, reproduce, images, known, expected, run=None):
    """The interop-result-v1 document of a run, with its known differences marked.

    expected has the results that are unsupported on purpose (load_expected)."""
    text = (ROOT / "versions.yaml").read_text()
    refs = report_to_results.references(text)
    kwargs = {"run": run} if run else {}
    ran = {r["id"] for r in results}
    waivers = [k for rid, k in known.items() if rid in ran]
    for res in results:
        k = known.get(res["id"])
        if k and res["outcome"] == "fail" and res["reason"] == k["reason"]:
            k["reproduced"] = True
            res.update(outcome="known-difference", waiver=k["id"], reason="%s (%s)" % (k["reason"], k["note"]))
    hold_to(expected, results)
    probe = {"name": "interop-probe", "version": interop_result.version_field(str(ROOT), "interop_version"), "independent": False}
    doc = {"schemaVersion": "1.0", "repository": "otfabric/s7comm-interop",
           "interopVersion": interop_result.version_field(str(ROOT), "interop_version"),
           "contractVersion": interop_result.version_field(str(ROOT), "contract_version"),
           "gitSha": interop_result.git_sha(str(ROOT)), "startedAt": started, "finishedAt": interop_result.now(),
           "host": interop_result.host(), "reproduce": reproduce, "results": results,
           "implementations": [report_to_results.implementation(a, img, refs, **kwargs) for a, img in images.items()] + [probe]}
    if waivers:
        doc["waivers"] = [{"id": k["id"], "scope": k["scope"], "evidence": k["evidence"], "reproduced": k["reproduced"]}
                          for k in waivers]
    return doc


def main(argv):
    if len(argv) < 5:
        print(__doc__, file=sys.stderr)
        return 2
    reports, started, reproduce, images, fixtures = argv[0], argv[1], argv[2], argv[3], argv[4:]
    roles = {"--clients": None, "--servers": None}
    while fixtures and fixtures[0] in roles:
        roles[fixtures[0]] = fixtures[1].split(",")
        fixtures = fixtures[2:]
    images = dict(part.partition("=")[::2] for part in images.split(","))
    all_fixtures = [r[0] for r in rows(ROOT / "tests" / "cases.tsv")]
    operations = [r[0] for r in rows(ROOT / "tests" / "client-operations.tsv")] if fixtures == all_fixtures else []
    known = load_known(ROOT / "tests" / "known-client-differences.tsv")
    doc = convert(reports, started, reproduce, images, fixtures, operations, known,
                  clients=roles["--clients"], servers=roles["--servers"], expected=load_expected(EXPECTED),
                  refusals=load_refusals(REFUSALS))
    path = str(Path(reports) / "results.json")
    interop_result.write(path, doc)
    bad = interop_result.schema_errors(doc) + interop_result.problems(doc)
    print("%s: %s" % (path, ", ".join("%d %s" % (doc["summary"][o], o) for o in interop_result.OUTCOMES)))
    for p in bad:
        print("FAIL " + p, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
