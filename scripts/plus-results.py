#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Judge the S7comm-plus runs of scripts/plus-interop.sh.

    plus-results.py serves <capabilities of a server> <fixture>
        exit 0 when the server declares every token that the fixture requires
    plus-results.py without-tls <host>:<port>
        opens a session without TLS and prints what the server did
    plus-results.py results <reports dir> <started> <reproduce command>
        <adapter>=<image>,... <client>,... <server>,... <fixture>...
        writes <reports dir>/results.json (interop-result-v1)

Results, with <client> and <server> the adapter names:

  plus.<client>.<server>.<fixture>   what the client saw, against the fixture
  plus-tls.<server>.without-tls      a server refuses a session without TLS

A fixture that a server cannot load is unsupported there, and so is a step that
the library of a client has no way to do. What a server refuses is a failure. One
that tests/known-plus-differences.tsv lists with exactly that reason is a known
difference; an entry that no longer reproduces fails the run.
"""

import importlib.util
import json
import socket
import struct
import sys
from pathlib import Path

import interop_result

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("client_results", ROOT / "scripts" / "client-results.py")
client_results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client_results)

KNOWN = ROOT / "tests" / "known-plus-differences.tsv"
FIXTURES = ROOT / "fixtures" / "s7commplus"


def missing(capabilities, fixture):
    """The tokens that the fixture requires and the server does not declare."""
    return sorted(set(fixture["requires"]) - set(capabilities["server"]))


def same(got, want):
    """Equal, in value and in kind: JSON's true is not 1. A whole float may lose its point."""
    if isinstance(want, list):
        return isinstance(got, list) and len(got) == len(want) and all(same(g, w) for g, w in zip(got, want))
    if isinstance(want, (bool, str)) or isinstance(got, (bool, str)):
        return type(got) is type(want) and got == want
    return got == want


def outcome(seen):
    return " ".join(x for x in (seen["outcome"], seen.get("returnValue")) if x)


def values(got, want):
    """What is wrong in the values of a read."""
    out = []
    for w, g in zip(want, got):
        expected = w.get("outcome", "success")
        if g["outcome"] != expected:
            out.append("%s: %s, want %s" % (w["name"], outcome(g), expected))
        elif expected == "success" and not same(g["value"], w["value"]):
            out.append("%s: %s, want %s" % (w["name"], json.dumps(g["value"]), json.dumps(w["value"])))
    if len(got) != len(want):
        out.append("%d values, want %d" % (len(got), len(want)))
    return out


def listed(got, want, text):
    """What is missing from a list, and what is there that should not be. The order is free."""
    got, want = sorted(map(text, got)), sorted(map(text, want))
    out = []
    if set(want) - set(got):
        out.append("no " + ", ".join(t for t in want if t not in got))
    if set(got) - set(want):
        out.append("also " + ", ".join(t for t in got if t not in want))
    return out or ([] if got == want else ["something is listed twice"])


def step_problems(expected, seen, device, pin):
    want = expected.get("outcome", "success")
    if seen["outcome"] != want:
        return ["%s, want %s" % (outcome(seen), want)]
    if want != "success":
        return []
    operation = expected["operation"]
    if operation == "session":
        out = [] if seen["certificateSha256"] == pin else ["the certificate is not the one of the server"]
        # Blanks are padding of the fields; one server sends them and one does not.
        got, wanted = ([f.strip() for f in t.split(";")] for t in (seen["device"], device))
        return out + ([] if got == wanted else ["device %s, want %s" % (json.dumps(seen["device"]), json.dumps(device))])
    if operation == "access-level":
        return [] if seen["access"] == expected["access"] else ["access %s, want %s" % (seen["access"], expected["access"])]
    if operation == "list-blocks":
        return listed(seen["blocks"], expected["blocks"], lambda b: "DB%d %s" % (b["number"], b["name"]))
    if operation == "browse":
        return listed(seen["members"], expected["members"], lambda m: "%s %s" % (m["name"], m["type"]))
    if operation == "read":
        return values(seen["values"], expected["values"])
    if operation == "concurrent-read":
        out = ["client %d: %s" % (i, p) for i, c in enumerate(seen["clients"]) for p in values(c, expected["values"])]
        return out + ([] if len(seen["clients"]) == expected["clients"] else ["%d clients" % len(seen["clients"])])
    if operation in ("type-by-number", "wrong-certificate", "reconnect"):
        return []
    return ["no rule for %s" % operation]


def judge(fixture, doc, pin):
    """(outcome, reason) of one run."""
    if doc["fixture"] != fixture["id"]:
        return "infra-error", "the document is of the fixture %s" % doc["fixture"]
    if doc["outcome"] != "success":
        return "fail", "no session: " + outcome(doc)
    failed, unable = [], []
    for index, expected in enumerate(fixture["expectations"]):
        name = "step %d %s: " % (index, expected["operation"])
        if index >= len(doc["steps"]):
            failed.append(name + "not run")
            continue
        seen = doc["steps"][index]
        if seen["outcome"] == "client-unsupported":
            unable.append(name + seen["error"])
            continue
        problems = step_problems(expected, seen, fixture["server"]["device"], pin)
        if problems:
            failed.append(name + "; ".join(problems))
    if failed:
        return "fail", "; ".join(failed)
    return ("unsupported", "; ".join(unable)) if unable else ("pass", "")


def logged(path):
    """The fields of the server_ready line of a server's log."""
    for line in Path(path).read_text(encoding="utf-8").splitlines() if Path(path).exists() else []:
        try:
            fields = json.loads(line)
        except ValueError:
            continue
        if isinstance(fields, dict) and fields.get("event") == "server_ready":
            return fields
    return {}


def fixture_result(reports, client, server, fixture, capabilities):
    path = Path(reports) / ("%s-%s" % (client, server)) / (fixture["id"] + ".json")
    res = {"id": "plus.%s.%s.%s" % (client, server, fixture["id"]), "suite": "s7commplus", "feature": fixture["id"],
           "durationMs": 0, "roles": {"client": client, "server": server}}
    lacks = missing(capabilities, fixture)
    if lacks:
        res.update(outcome="unsupported", reason="the server does not declare " + ", ".join(lacks))
        return res
    res["evidence"] = ["%s/%s-%s/%s.json" % (reports, client, server, fixture["id"])]
    doc = client_results.load(path)
    ready = logged(path.with_suffix(".server.log"))
    if not ready:
        bad = ["the server did not get ready"]
    elif doc is None:
        bad = ["the client left no document"]
    else:
        bad = client_results.check_document.errors(doc, "plus-client-result", client)
    if bad:
        res.update(outcome="infra-error", reason="; ".join(bad)[:300])
        return res
    res["outcome"], reason = judge(fixture, doc, ready.get("certificate_sha256"))
    if reason:
        res["reason"] = reason
    return res


def tls_result(reports, server):
    path = "%s/%s.without-tls.json" % (reports, server)
    res = {"id": "plus-tls.%s.without-tls" % server, "suite": "s7commplus", "feature": "without-tls", "durationMs": 0,
           "roles": {"client": "interop-probe", "server": server}, "evidence": [path]}
    doc = client_results.load(path)
    if not doc or "answer" not in doc:
        res.update(outcome="infra-error", reason="the server was not asked")
    elif doc["answer"] == "closed":
        res["outcome"] = "pass"
    else:
        res.update(outcome="fail", reason="the server answers a session without TLS: " + doc["answer"])
    return res


def without_tls(address):
    """Send CreateObject right after the COTP connection, without InitSSL and TLS.

    Only the head of the request is there, which tells a server what is asked. It
    opens no session that anything uses, and there is no session key in it.
    """
    host, _, port = address.rpartition(":")
    with socket.create_connection((host, int(port)), timeout=5) as s:

        def frame(cotp, data=b""):
            s.sendall(struct.pack(">BBH", 3, 0, 4 + len(cotp) + len(data)) + cotp + data)

        def answer():
            try:
                return s.recv(4096)
            except socket.timeout:
                return None
            except ConnectionError:
                return b""

        called = b"SIMATIC-ROOT-HMI"
        variable = b"\xc0\x01\x0a\xc1\x02\x06\x00\xc2" + bytes([len(called)]) + called
        frame(bytes([6 + len(variable), 0xE0, 0, 0, 0, 1, 0]) + variable)
        confirm = answer()
        if not confirm or confirm[5:6] != b"\xd0":
            return {"connected": False}
        body = b"\x31\x00\x00\x04\xca\x00\x00\x00\x01\x00\x00\x01\x20\x36" + b"\x00\x00\x01\x1d\x00\x04" + bytes(8)
        frame(b"\x02\xf0\x80", b"\x72\x01" + struct.pack(">H", len(body)) + body + b"\x72\x01\x00\x00")
        got = answer()
    if got is None:
        return {"connected": True, "answer": "nothing within 5 s"}
    # 0x80 is a COTP disconnect request.
    return {"connected": True, "answer": "closed" if not got or got[5:6] == b"\x80" else "a reply of S7comm-plus"}


def results(argv):
    reports, started, reproduce = argv[:3]
    images = dict(part.partition("=")[::2] for part in argv[3].split(","))
    clients, servers = argv[4].split(","), argv[5].split(",")
    fixtures = [json.loads((FIXTURES / (f + ".json")).read_text(encoding="utf-8")) for f in argv[6:]]
    out = []
    for server in servers:
        capabilities = json.loads((Path(reports) / (server + ".capabilities.json")).read_text(encoding="utf-8"))
        out += [fixture_result(reports, c, server, f, capabilities) for c in clients for f in fixtures]
        out.append(tls_result(reports, server))
    doc = client_results.finish(out, started, reproduce, images, client_results.load_known(KNOWN))
    path = str(Path(reports) / "results.json")
    interop_result.write(path, doc)
    bad = interop_result.schema_errors(doc) + interop_result.problems(doc)
    print("%s: %s" % (path, ", ".join("%d %s" % (doc["summary"][o], o) for o in interop_result.OUTCOMES)))
    for p in bad:
        print("FAIL " + p, file=sys.stderr)
    return 1 if bad else 0


def main(argv):
    if len(argv) == 3 and argv[0] == "serves":
        capabilities, fixture = (json.loads(Path(p).read_text(encoding="utf-8")) for p in argv[1:])
        return 1 if missing(capabilities, fixture) else 0
    if len(argv) == 2 and argv[0] == "without-tls":
        print(json.dumps(without_tls(argv[1])))
        return 0
    if len(argv) > 7 and argv[0] == "results":
        return results(argv[1:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
