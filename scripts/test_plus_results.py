#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tests of scripts/plus-results.py that need no Docker."""

import importlib.util
import json
import os
import socket
import tempfile
import threading
import unittest
from collections import Counter
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("plus_results", os.path.join(HERE, "plus-results.py"))
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)

PIN = "ab" * 32
DECLARED = {"plus.session", "plus.access-level", "plus.block-list", "plus.browse", "plus.read"}
FIXTURE = {"id": "f", "requires": ["plus.read"], "server": {"device": "1;X ;V2.9"}, "expectations": [
    {"operation": "session"},
    {"operation": "access-level", "access": "full"},
    {"operation": "list-blocks", "blocks": [{"number": 1, "name": "A"}]},
    {"operation": "browse", "members": [{"name": "A.b", "type": "BOOL"}]},
    {"operation": "read", "values": [{"name": "A.b", "type": "BOOL", "value": True},
                                     {"name": "A.no", "type": "INT", "outcome": "name-unknown"}]},
    {"operation": "wrong-certificate", "outcome": "certificate-refused"},
    {"operation": "concurrent-read", "clients": 2, "values": [{"name": "A.b", "type": "BOOL", "value": True}]},
    {"operation": "type-by-number", "block": 1}]}


def document():
    read = [{"name": "A.b", "outcome": "success", "value": True}]
    steps = [{"device": "1;X;V2.9", "certificateSha256": PIN, "tlsVersion": "TLSv1.3"}, {"access": "full"}, {"blocks": [{"number": 1, "name": "A"}]},
             {"members": [{"name": "A.b", "type": "BOOL"}]}, {"values": read + [{"name": "A.no", "outcome": "name-unknown"}]},
             {"outcome": "certificate-refused", "error": "it is " + ":".join([PIN[:2].upper()] * 32)}, {"clients": [read, read]},
             {"type": "0x92000002", "answerOctets": 152}]
    return {"schemaVersion": "1.0", "document": "plus-client-result", "operation": "plus-run-fixture", "fixture": "f",
            "implementation": {"name": "c", "adapterVersion": "0", "upstream": "x", "upstreamVersion": "1", "independentEngine": True},
            "target": {"host": "h", "port": 102}, "outcome": "success",
            "steps": [dict({"index": i, "operation": e["operation"], "outcome": "success"}, **s)
                      for i, (e, s) in enumerate(zip(FIXTURE["expectations"], steps))]}


class Judge(unittest.TestCase):
    def changed(self, step, **fields):
        doc = document()
        doc["steps"][step].update(fields)
        return pr.judge(FIXTURE, doc, PIN, DECLARED)

    def test_all_as_expected(self):
        self.assertEqual(pr.judge(FIXTURE, document(), PIN, DECLARED), ("pass", ""))

    def test_every_step_can_fail(self):
        for index, fields, want in (
                (0, {"certificateSha256": "cd" * 32}, "the certificate"),
                (0, {"device": "1;Y;V2.9"}, "device"),
                (0, {"tlsVersion": "TLSv1"}, 'TLS version "TLSv1"'),
                (0, {"tlsVersion": ""}, "TLS version"),
                (1, {"operation": "browse"}, "the client reports step 1 browse"),
                (1, {"index": 2}, "the client reports step 2 access-level"),
                (1, {"access": "none"}, "access none, want full"),
                (2, {"blocks": []}, "no DB1 A"),
                (2, {"blocks": [{"number": 1, "name": "A"}] * 2}, "listed twice"),
                (3, {"members": [{"name": "A.b", "type": "BYTE"}]}, "no A.b BOOL; also A.b BYTE"),
                (4, {"values": []}, "0 values, want 2"),
                (4, {"values": [{"name": "A.b", "outcome": "success", "value": 1}, {"name": "A.no", "outcome": "name-unknown"}]},
                 "A.b: 1, want true"),
                (4, {"values": [{"name": "A.b", "outcome": "success", "value": True}, {"name": "A.no", "outcome": "success", "value": 0}]},
                 "A.no: success, want name-unknown"),
                (4, {"values": [{"name": "A.no", "outcome": "success", "value": True}, {"name": "A.b", "outcome": "name-unknown"}]},
                 "A.b: the client names A.no; A.no: the client names A.b"),
                (5, {"outcome": "success"}, "success, want certificate-refused"),
                (5, {"error": "handshake failure: no shared cipher"}, "the error does not name the certificate"),
                (6, {"clients": []}, "0 clients"),
                (7, {"answerOctets": 0}, "the answer is empty"),
                (7, {"type": "0x00000000"}, "no type number"),
                (7, {"outcome": "refused", "returnValue": "0x8020AB001992FFF4"}, "refused 0x8020AB001992FFF4, want success")):
            status, reason = self.changed(index, **fields)
            self.assertEqual(status, "fail", fields)
            self.assertTrue(reason.startswith("step %d " % index) and want in reason, reason)

    def test_what_a_library_cannot_do_is_no_pass_and_hides_no_failure(self):
        cannot = {"outcome": "client-unsupported", "error": "no call"}
        self.assertEqual(self.changed(7, **cannot), ("unsupported", "step 7 type-by-number: no call"))
        doc = document()
        doc["steps"][7].update(cannot)
        doc["steps"][1]["access"] = "none"
        self.assertEqual(pr.judge(FIXTURE, doc, PIN, DECLARED)[0], "fail")

    def test_a_client_can_do_what_it_declares(self):
        for index, e in enumerate(FIXTURE["expectations"]):
            doc = document()
            doc["steps"][index] = {"index": index, "operation": e["operation"], "outcome": "client-unsupported", "error": "no call"}
            status, reason = pr.judge(FIXTURE, doc, PIN, DECLARED | {"plus.type-by-number"})
            self.assertEqual((status, reason), ("fail", "step %d %s: client-unsupported, and the client declares %s: no call"
                                                % (index, e["operation"], pr.TOKENS[e["operation"]])))
            self.assertEqual(pr.judge(FIXTURE, doc, PIN, set())[0], "unsupported")

    WRITES = {"id": "f", "requires": ["plus.write"], "server": {"device": "1;X ;V2.9", "writable": ["A.b"]}, "expectations": [
        {"operation": "write", "name": "A.b", "type": "INT", "value": 2},
        {"operation": "write", "name": "A.c", "type": "INT", "value": 2, "outcome": "not-sent"},
        {"operation": "write", "name": "A.c", "type": "INT", "value": 2, "outcome": "refused", "unlisted": True},
        {"operation": "write-address", "name": "A.b", "type": "BOOL", "value": True, "outcome": "refused", "errorCode": -2},
        {"operation": "write", "name": "A.b", "type": "INT", "value": 3, "outcome": "timeout"}]}

    def writes(self, asked, *changes):
        """The judgement of a run whose steps are as expected, with changes, and a server that was asked for those writes."""
        doc = document()
        doc["steps"] = [{"index": i, "operation": e["operation"], "outcome": e.get("outcome", "success")}
                        for i, e in enumerate(self.WRITES["expectations"])]
        doc["steps"][3]["returnValue"] = "0x800989001176FFFE"
        for step, fields in changes:
            doc["steps"][step].update(fields)
        return pr.judge(self.WRITES, doc, PIN, DECLARED | {"plus.write"}, Counter(asked))

    def test_writes(self):
        # A refused write may be missing in the log of the server, and every other one not.
        for asked in ({"A.b": 3, "A.c": 1}, {"A.b": 2}):
            self.assertEqual(self.writes(asked), ("pass", ""))
        for asked, want in (({"A.b": 1}, "writes of A.b that the server was asked for: 1, want 2"),
                            ({"A.b": 4}, "writes of A.b that the server was asked for: 4, want 3"),
                            ({"A.b": 3, "A.c": 2}, "writes of A.c that the server was asked for: 2, want 1"),
                            ({"A.b": 3, "A.d": 1}, "writes of A.d that the server was asked for: 1, want 0")):
            self.assertEqual(self.writes(asked), ("fail", want))

    def test_every_write_can_fail(self):
        for step, fields, want in ((0, {"outcome": "refused", "returnValue": "0x0000000000008104"}, "step 0 write: refused 0x0000000000008104, want success"),
                                   (1, {"outcome": "refused"}, "step 1 write: refused, want not-sent"),
                                   (2, {"outcome": "success"}, "step 2 write: success, want refused"),
                                   (3, {"returnValue": "0x0000000000008104"}, "step 3 write-address: refused with the error -32508, want -2"),
                                   (4, {"outcome": "success"}, "step 4 write: success, want timeout")):
            self.assertEqual(self.writes({"A.b": 3}, (step, fields)), ("fail", want))

    def test_after_a_write_that_a_library_cannot_do_nothing_is_judged(self):
        self.assertEqual(self.writes({"A.b": 2}, (3, {"outcome": "client-unsupported", "error": "no call"}), (4, {"outcome": "success"})),
                         ("unsupported", "step 3 write-address: no call; the steps after it are not judged"))
        self.assertEqual(self.writes({"A.b": 2}, (3, {"outcome": "client-unsupported", "error": "no call"}), (1, {"outcome": "refused"}))[0], "fail")
        self.assertEqual(self.writes({"A.b": 2}, (0, {"outcome": "client-unsupported", "error": "no call"}))[0], "fail")

    def test_a_write_in_a_fixture_without_writes_fails(self):
        self.assertEqual(pr.judge(FIXTURE, document(), PIN, DECLARED, Counter(["A.b"])),
                         ("fail", "writes of A.b that the server was asked for: 1, want 0"))

    def test_a_certificate_error_without_a_known_certificate_proves_nothing(self):
        self.assertEqual(pr.judge(FIXTURE, document(), None, DECLARED)[0], "fail")
        self.assertEqual(pr.judge(FIXTURE, document(), "", DECLARED)[0], "fail")

    def test_no_session_and_another_number_of_steps_fail(self):
        doc = document()
        doc["steps"].append(dict(doc["steps"][0], index=8))
        self.assertEqual(pr.judge(FIXTURE, doc, PIN, DECLARED), ("fail", "9 steps, the fixture has 8"))
        doc["steps"] = doc["steps"][:7]
        self.assertEqual(pr.judge(FIXTURE, doc, PIN, DECLARED), ("fail", "step 7 type-by-number: not run"))
        doc.update(outcome="timeout", steps=[])
        self.assertEqual(pr.judge(FIXTURE, doc, PIN, DECLARED), ("fail", "no session: timeout"))

    def test_an_unknown_operation_never_passes(self):
        self.assertEqual(pr.step_problems({"operation": "new"}, {"outcome": "success"}, "", PIN), ["no rule for new"])

    def test_numbers(self):
        self.assertTrue(pr.same(3.0, 3) and pr.same([1, 2], [1, 2]) and pr.same("1", "1"))
        self.assertFalse(pr.same("1", 1) or pr.same(True, 1) or pr.same(1, True) or pr.same([1], [1, 2]) or pr.same(1, [1]))


class Results(unittest.TestCase):
    def result(self, doc, tokens=("plus.read",), ready=True):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "c-s"
            folder.mkdir()
            if doc is not None:
                (folder / "f.json").write_text(json.dumps(doc))
            line = {"event": "server_ready", "certificate_sha256": PIN} if ready else {"event": "fatal_error"}
            (folder / "f.server.log").write_text("a line that is no JSON\n" + json.dumps(line) + "\n")
            return pr.fixture_result(d, "c", "s", FIXTURE, {"s": {"server": list(tokens)}, "c": {"client": sorted(DECLARED)}})

    def test_outcomes(self):
        self.assertEqual(self.result(document())["outcome"], "pass")
        self.assertEqual(self.result(None)["outcome"], "infra-error")
        self.assertEqual(self.result(document(), ready=False)["reason"], "the server did not get ready")
        self.assertEqual(self.result(document(), tokens=())["reason"], "the server does not declare plus.read")

    def test_the_answer_without_tls(self):
        refused = {"event": "security_refused", "detail": "a client without TLS; see x"}
        for answer, line, want in (("closed", refused, "pass"), ("closed", dict(refused, detail="wrong password"), "fail"),
                                   ("closed", {"event": "server_ready"}, "fail"), ("closed", None, "fail"),
                                   ("a reply of S7comm-plus", refused, "fail"), (None, refused, "infra-error")):
            with tempfile.TemporaryDirectory() as d:
                if line:
                    (Path(d) / "s.without-tls.server.log").write_text(json.dumps(line))
                (Path(d) / "s.without-tls.json").write_text(json.dumps({"answer": answer} if answer else {"connected": False}))
                res = pr.tls_result(d, "s")
                self.assertEqual(res["outcome"], want)
                if want == "pass":
                    self.assertEqual(res["reason"], "closed, and the library logs: a client without TLS; see x")

    def asked(self, replies):
        """without_tls against a server that sends one reply for each frame, and then closes."""
        with socket.create_server(("127.0.0.1", 0)) as listener:
            def serve():
                peer, _ = listener.accept()
                with peer:
                    for reply in replies:
                        peer.recv(4096)
                        peer.sendall(reply)
                    peer.recv(4096) if len(replies) < 2 else None
            thread = threading.Thread(target=serve)
            thread.start()
            try:
                return pr.without_tls("127.0.0.1:%d" % listener.getsockname()[1])
            finally:
                thread.join()

    def test_without_tls(self):
        confirm = bytes.fromhex("0300000b06d00001000100")
        self.assertEqual(self.asked([confirm])["answer"], "closed")
        self.assertEqual(self.asked([confirm, bytes.fromhex("0300000b06800001000100")])["answer"], "closed")
        self.assertEqual(self.asked([confirm, bytes.fromhex("0300000802f08072")])["answer"], "a reply of S7comm-plus")
        self.assertEqual(self.asked([b"\x15\x03\x03\x00\x02\x02\x28", b""]), {"connected": False})


class Lists(unittest.TestCase):
    def test_every_fixture_operation_has_a_rule(self):
        for path in pr.FIXTURES.glob("*.json"):
            for e in json.loads(path.read_text(encoding="utf-8"))["expectations"]:
                self.assertIn(e["operation"], pr.TOKENS, path.name)
                seen = {"outcome": "success", "certificateSha256": "", "device": "", "access": "", "blocks": [], "members": [], "values": [], "clients": []}
                self.assertNotIn("no rule for", str(pr.step_problems(e, dict(seen, outcome=e.get("outcome", "success")), "", "")), path.name)


if __name__ == "__main__":
    unittest.main()
