#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stands in for docker and for interop-probe in scripts/test_suites.py.

It knows the calls of scripts/lib.sh only. A server is a file with its adapter and
its fixture, and a client prints the document that the fixture asks for, with the
differences that tests/known-plus-differences.tsv lists. No protocol runs here: what
is tested is that the scripts of a suite notice when something is wrong.

Environment: FAKE_STATE, a directory; FAKE_PORTS, "<adapter>=<port>,..." of the
listeners for the question without TLS; FAKE_BREAK, what is wrong with which image,
"<adapter>:<a name of BREAKS>"; FAKE_JUDGED, the judgement of interop-probe.
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("FAKE_STATE", "."))
PIN = "ab" * 32
SHARED = ["plus.access-level", "plus.block-list", "plus.browse", "plus.read", "plus.session"]
DECLARED = ["plus.access-refused", "plus.areas", "plus.structures"]
CAPABILITIES = {
    "java": {"server": SHARED + DECLARED, "client": SHARED + DECLARED + ["operation.multi-item"]},
    "plus-python": {"server": SHARED + ["plus.other-blocks", "plus.recorded-types", "plus.type-by-number"],
                    "client": SHARED + DECLARED + ["plus.type-by-number"]},
    "python": {"server": [], "client": ["area.db", "area.inputs", "area.markers", "area.outputs", "operation.bit",
                                        "operation.multi-item-read", "operation.read"]}}
BREAKS = ("server-value", "server-firmware", "server-dies", "server-token", "server-silent", "client-ignores-pin",
          "client-unsupported", "client-token-and-unsupported", "client-value", "client-tls", "client-operation",
          "client-steps", "client-can-do-more", "client-declares-all")


def broken(adapter, what):
    if what not in BREAKS:
        raise SystemExit("no such break: " + what)
    return os.environ.get("FAKE_BREAK") == "%s:%s" % (adapter, what)


def after(argv, option):
    return argv[argv.index(option) + 1]


def adapter_of(argv):
    image = next(a for a in argv if a.startswith("s7comm-interop-"))
    return image[len("s7comm-interop-"):].partition(":")[0], argv[argv.index(image) + 1:]


def capabilities(adapter):
    doc = {role: list(tokens) for role, tokens in CAPABILITIES[adapter].items()}
    if broken(adapter, "server-token"):
        doc["server"].remove("plus.read")
    if broken(adapter, "client-token-and-unsupported"):
        doc["client"].remove("plus.read")
    if broken(adapter, "client-declares-all"):
        doc["client"].append("operation.multi-item")
    return doc


def values(wanted, client, server):
    out = []
    for w in wanted:
        v = {"name": w["name"], "outcome": w.get("outcome", "success")}
        if v["outcome"] == "success":
            v["value"] = w["value"]
            if type(w["value"]) is int and (broken(server, "server-value") or broken(client, "client-value")):
                v["value"] += 1
        out.append(v)
    return out


def step(expected, fixture, client, server):
    operation = expected["operation"]
    s = {"operation": operation, "outcome": expected.get("outcome", "success")}
    if operation == "session":
        device = fixture["server"]["device"]
        s.update(device=device.replace("V2.9", "V2.8") if broken(server, "server-firmware") else device,
                 certificateSha256=PIN, tlsVersion="TLSv1.1" if broken(client, "client-tls") else "TLSv1.3")
    elif operation == "access-level":
        s["access"] = expected["access"]
    elif operation == "list-blocks":
        if server == "plus-python" and s["outcome"] == "refused":
            s["outcome"] = "success"
        s["blocks"] = expected.get("blocks", [])
    elif operation == "browse":
        s["members"] = expected["members"]
    elif operation == "read":
        s["values"] = values(expected["values"], client, server)
    elif operation == "concurrent-read":
        s["clients"] = [values(expected["values"], client, server)] * expected["clients"]
    elif operation == "wrong-certificate":
        s["error"] = "the certificate is %s" % PIN
        if broken(client, "client-ignores-pin"):
            s["outcome"] = "success"
    elif operation == "type-by-number":
        s.update(type="0x92000002", answerOctets=152)
        if client == "java" and not broken(client, "client-can-do-more"):
            return {"operation": operation, "outcome": "client-unsupported",
                    "error": "the library asks for all types at once, never for one"}
        if server == "java":
            s.update(outcome="refused", returnValue="0x8020AB001992FFF4")
    if (client, server, fixture["id"]) == ("plus-python", "java", "areas"):
        areas = {"Alarm": "MArea.Alarm", "Level": "MArea.Level", "Start": "IArea.Start", "Lamp": "QArea.Lamp"}
        if operation == "browse":
            s["members"] = [dict(m, name=areas[m["name"]]) for m in s["members"]]
        if operation == "read":
            s["values"] = [{"name": v["name"], "outcome": "name-unknown"} for v in s["values"]]
    if operation == "read" and (broken(client, "client-unsupported") or broken(client, "client-token-and-unsupported")):
        s = {"operation": operation, "outcome": "client-unsupported", "error": "no way to read"}
    if operation == "browse" and broken(client, "client-operation"):
        s["operation"] = "read"
    return s


def implementation(name):
    return {"name": name, "adapterVersion": "0", "upstream": "x", "upstreamVersion": "1", "independentEngine": True}


def plus_document(client, server, fixture):
    doc = {"schemaVersion": "1.0", "document": "plus-client-result", "implementation": implementation(client),
           "operation": "plus-run-fixture", "target": {"host": "127.0.0.1", "port": 102}, "fixture": fixture["id"]}
    if broken(server, "server-dies"):
        return dict(doc, outcome="transport-failure", error="no connection", steps=[])
    steps = [step(e, fixture, client, server) for e in fixture["expectations"]]
    if broken(client, "client-steps"):
        steps.append(dict(steps[0]))
    return dict(doc, outcome="success", steps=[dict(s, index=i) for i, s in enumerate(steps)])


def classic_document(client, fixture):
    return {"schemaVersion": "1.0", "document": "client-result", "implementation": implementation(client),
            "operation": "run-fixture", "target": {"host": "127.0.0.1", "port": 102, "rack": 0, "slot": 2},
            "outcome": "success", "result": {"fixture": fixture, "steps": []}}


def run(argv):
    adapter, command = adapter_of(argv)
    if "-d" in argv:
        fixture = next(a for a in argv if a.startswith("SNAP_INTEROP_FIXTURE=")).rpartition("/")[2].partition(".")[0]
        cid = "%s_%s_%d" % (adapter, fixture, os.getpid())
        (STATE / cid).write_text(json.dumps([adapter, fixture]))
        print(cid)
    elif command[0] == "print-capabilities":
        print(json.dumps(capabilities(adapter)))
    else:
        server, _ = json.loads((STATE / after(argv, "--network").partition(":")[2]).read_text())
        fixture = after(argv, "--fixture").rpartition("/")[2].partition(".")[0]
        if command[1] == "run-fixture":
            print(json.dumps(classic_document(adapter, fixture)))
        else:
            loaded = json.loads((ROOT / "fixtures" / "s7commplus" / (fixture + ".json")).read_text(encoding="utf-8"))
            print(json.dumps(plus_document(adapter, server, loaded)))


def logs(cid):
    server, _ = json.loads((STATE / cid).read_text())
    print(json.dumps({"event": "server_ready", "certificate_sha256": PIN}))
    if server == "java" and not broken(server, "server-silent"):
        print(json.dumps({"event": "security_refused", "detail": "a client without TLS"}))


def main(argv):
    if argv[0] == "run":
        run(argv)
    elif argv[0] == "logs":
        logs(argv[1])
    elif argv[0] == "port":
        server, _ = json.loads((STATE / argv[1]).read_text())
        print("127.0.0.1:" + dict(p.split("=") for p in os.environ["FAKE_PORTS"].split(","))[server])
    elif argv[0] == "judge":
        Path(after(argv, "--out")).write_text(os.environ["FAKE_JUDGED"])
    elif argv[0] not in ("rm", "ps", "image", "version"):
        raise SystemExit("fake docker: no command " + argv[0])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
