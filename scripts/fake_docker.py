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
BREAKS = ("server-value", "server-firmware", "server-dies", "server-token", "server-silent", "client-ignores-pin",
          "client-unsupported", "client-token-and-unsupported", "client-value", "client-tls", "client-operation",
          "client-steps", "client-can-do-more", "client-declares-all", "client-forgets-token", "no-capabilities",
          "server-writes-all", "server-no-writes", "server-writes-beside", "server-checks-type", "server-checks-checksum",
          "server-no-checksum", "client-writes-twice", "client-sends-unlisted", "client-checks-finite", "client-sends-nan")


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
    """The tokens of tests/capabilities.tsv, and what is wrong with them."""
    doc = {"schemaVersion": "1.0", "document": "capabilities", "implementation": implementation(adapter), "roles": ["server", "client"]}
    for line in (ROOT / "tests" / "capabilities.tsv").read_text(encoding="utf-8").splitlines():
        if line.startswith(adapter + "\t"):
            doc[line.split("\t")[1]] = line.split("\t")[2].split(",")
    if broken(adapter, "no-capabilities"):
        raise SystemExit(3)
    if broken(adapter, "server-token"):
        doc["server"].remove("plus.read")
    if broken(adapter, "client-token-and-unsupported") or broken(adapter, "client-forgets-token"):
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


class Memory:
    """The values of a fixture that writes, and what the two servers and clients do with a write."""

    def __init__(self, fixture, client, server, log):
        self.client, self.server, self.log = client, server, log
        self.values = {v["name"]: v.get("value") for v in fixture["expectations"][0].get("values", [])}
        self.types = {v["name"]: v["type"] for v in fixture["expectations"][0].get("values", [])}
        self.writable = fixture["server"].get("writable", [])
        self.faults = {f["name"]: f for f in fixture["server"].get("writeFaults", [])}

    def refused(self, e, right):
        """The error of a server that refuses the value, or None."""
        name, python = e["name"], self.server == "plus-python"
        other = python and not broken(self.server, "server-checks-type")
        if broken(self.server, "server-no-writes") or name not in self.writable and not broken(self.server, "server-writes-all"):
            return 0x8104 if python else 0x8020AB001992FF9C
        if e["type"] != self.types[name] and not (other and e["type"] != "BOOL"):
            return 0x8104 if other else 0x8020AB001992FFFE
        compares = broken(self.server, "server-checks-checksum") if python else not broken(self.server, "server-no-checksum")
        return 0x8020AB001992FFEF if not right and compares else None

    def write(self, e):
        name, value, python = e["name"], e["value"], self.client == "plus-python"
        if e["operation"] == "write-address" and not python:
            return {"outcome": "client-unsupported", "error": "the library always sends its own type and checksum"}
        if name not in self.values:
            return {"outcome": "name-unknown"}
        finite = value not in ("NaN", "-Infinity") or (broken(self.client, "client-sends-nan") if not python
                                                     else not broken(self.client, "client-checks-finite"))
        listed = name in self.writable or e.get("unlisted") or broken(self.client, "client-sends-unlisted")
        if not finite or not listed or e["operation"] == "write" and e["type"] != self.types[name]:
            return {"outcome": "not-sent"}
        for _ in range(2 if broken(self.client, "client-writes-twice") else 1):
            with open(self.log, "a", encoding="utf-8") as log:
                log.write(json.dumps({"event": "write_asked", "name": name}) + "\n")
        error = self.refused(e, "checksum" not in e or e.get("outcome") != "refused")
        if error:
            return {"outcome": "refused", "returnValue": "0x%016X" % error}
        fault = self.faults.get(name)
        if not fault or fault["stored"]:
            # 2.5 is the Real that has the octets of the DWord in the fixture write-type.
            self.values[name] = value if e["type"] == self.types[name] else 2.5
        if broken(self.server, "server-writes-beside"):
            self.values[next(n for n in self.values if n != name)] = 0
        return {"outcome": "success" if not fault else {"no-answer": "timeout", "disconnect": "transport-failure"}[fault["fault"]]}


def step(expected, fixture, client, server, memory):
    operation = expected["operation"]
    s = {"operation": operation, "outcome": expected.get("outcome", "success")}
    if operation in ("write", "write-address"):
        return dict(s, **memory.write(expected))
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
        if memory.writable:
            s["values"] = [dict(v, value=memory.values[v["name"]]) for v in s["values"]]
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


def plus_document(client, server, fixture, log):
    doc = {"schemaVersion": "1.0", "document": "plus-client-result", "implementation": implementation(client),
           "operation": "plus-run-fixture", "target": {"host": "127.0.0.1", "port": 102}, "fixture": fixture["id"]}
    if broken(server, "server-dies"):
        return dict(doc, outcome="transport-failure", error="no connection", steps=[])
    memory = Memory(fixture, client, server, log)
    steps = [step(e, fixture, client, server, memory) for e in fixture["expectations"]]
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
        cid = after(argv, "--network").partition(":")[2]
        server, _ = json.loads((STATE / cid).read_text())
        fixture = after(argv, "--fixture").rpartition("/")[2].partition(".")[0]
        if command[1] == "run-fixture":
            print(json.dumps(classic_document(adapter, fixture)))
        else:
            loaded = json.loads((ROOT / "fixtures" / "s7commplus" / (fixture + ".json")).read_text(encoding="utf-8"))
            print(json.dumps(plus_document(adapter, server, loaded, STATE / (cid + ".log"))))


def logs(cid):
    server, _ = json.loads((STATE / cid).read_text())
    print(json.dumps({"event": "server_ready", "certificate_sha256": PIN}))
    asked = STATE / (cid + ".log")
    print(asked.read_text(encoding="utf-8") if asked.exists() else "", end="")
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
