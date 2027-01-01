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
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("plus_results", os.path.join(HERE, "plus-results.py"))
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)

PIN = "ab" * 32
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
    steps = [{"device": "1;X;V2.9", "certificateSha256": PIN}, {"access": "full"}, {"blocks": [{"number": 1, "name": "A"}]},
             {"members": [{"name": "A.b", "type": "BOOL"}]}, {"values": read + [{"name": "A.no", "outcome": "name-unknown"}]},
             {"outcome": "certificate-refused"}, {"clients": [read, read]}, {}]
    return {"schemaVersion": "1.0", "document": "plus-client-result", "operation": "plus-run-fixture", "fixture": "f",
            "implementation": {"name": "c", "adapterVersion": "0", "upstream": "x", "upstreamVersion": "1", "independentEngine": True},
            "target": {"host": "h", "port": 102}, "outcome": "success",
            "steps": [dict({"index": i, "operation": e["operation"], "outcome": "success"}, **s)
                      for i, (e, s) in enumerate(zip(FIXTURE["expectations"], steps))]}


class Judge(unittest.TestCase):
    def changed(self, index, **fields):
        doc = document()
        doc["steps"][index].update(fields)
        return pr.judge(FIXTURE, doc, PIN)

    def test_all_as_expected(self):
        self.assertEqual(pr.judge(FIXTURE, document(), PIN), ("pass", ""))

    def test_every_step_can_fail(self):
        for index, fields, want in (
                (0, {"certificateSha256": "cd" * 32}, "the certificate"),
                (0, {"device": "1;Y;V2.9"}, "device"),
                (1, {"access": "none"}, "access none, want full"),
                (2, {"blocks": []}, "no DB1 A"),
                (2, {"blocks": [{"number": 1, "name": "A"}] * 2}, "listed twice"),
                (3, {"members": [{"name": "A.b", "type": "BYTE"}]}, "no A.b BOOL; also A.b BYTE"),
                (4, {"values": []}, "0 values, want 2"),
                (4, {"values": [{"name": "A.b", "outcome": "success", "value": 1}, {"name": "A.no", "outcome": "name-unknown"}]},
                 "A.b: 1, want true"),
                (4, {"values": [{"name": "A.b", "outcome": "success", "value": True}, {"name": "A.no", "outcome": "success", "value": 0}]},
                 "A.no: success, want name-unknown"),
                (5, {"outcome": "success"}, "success, want certificate-refused"),
                (6, {"clients": []}, "0 clients"),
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
        self.assertEqual(pr.judge(FIXTURE, doc, PIN)[0], "fail")

    def test_no_session_and_missing_steps_fail(self):
        doc = document()
        doc["steps"].pop()
        self.assertEqual(pr.judge(FIXTURE, doc, PIN), ("fail", "step 7 type-by-number: not run"))
        doc.update(outcome="timeout", steps=[])
        self.assertEqual(pr.judge(FIXTURE, doc, PIN), ("fail", "no session: timeout"))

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
            return pr.fixture_result(d, "c", "s", FIXTURE, {"server": list(tokens)})

    def test_outcomes(self):
        self.assertEqual(self.result(document())["outcome"], "pass")
        self.assertEqual(self.result(None)["outcome"], "infra-error")
        self.assertEqual(self.result(document(), ready=False)["reason"], "the server did not get ready")
        self.assertEqual(self.result(document(), tokens=())["reason"], "the server does not declare plus.read")

    def test_the_answer_without_tls(self):
        for answer, want in (("closed", "pass"), ("a reply of S7comm-plus", "fail"), (None, "infra-error")):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "s.without-tls.json").write_text(json.dumps({"answer": answer} if answer else {"connected": False}))
                self.assertEqual(pr.tls_result(d, "s")["outcome"], want)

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
                seen = {"outcome": "success", "certificateSha256": "", "device": "", "access": "", "blocks": [], "members": [], "values": [], "clients": []}
                self.assertNotIn("no rule for", str(pr.step_problems(e, dict(seen, outcome=e.get("outcome", "success")), "", "")), path.name)


if __name__ == "__main__":
    unittest.main()
