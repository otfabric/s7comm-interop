#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tests of scripts/client-results.py that need no Docker."""

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

import interop_result

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("client_results", os.path.join(HERE, "client-results.py"))
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)

SZL = {"id": 17, "index": 0, "recordLength": 2, "recordCount": 1, "dataHex": "0102"}


def document(client, operation, outcome="success", result=None):
    doc = {"schemaVersion": "1.0", "document": "client-result", "operation": operation, "outcome": outcome,
           "implementation": {"name": client, "adapterVersion": "0", "upstream": "x", "upstreamVersion": "1", "independentEngine": True},
           "target": {"host": "h", "port": 102, "rack": 0, "slot": 2}}
    if result is not None:
        doc["result"] = result
    return doc


def convert(judged, operations=None, known=None):
    """judged: (client, server) -> status and reason of basic-db; None leaves no judgement."""
    with tempfile.TemporaryDirectory() as d:
        for client in ("native", "python"):
            for server in ("native", "python"):
                path = Path(d) / ("%s-%s" % (client, server))
                path.mkdir()
                (path / "basic-db.json").write_text(json.dumps(document(client, "run-fixture", result={"fixture": "basic-db", "steps": []})))
                status = judged.get((client, server), ("pass", ""))
                if status:
                    (path / "basic-db.judged").write_text(json.dumps({"status": status[0], "reason": status[1]}))
                for op, docs in (operations or {}).items():
                    if docs[client] is not None:
                        (path / ("op-%s.json" % op)).write_text(json.dumps(docs[client]))
        doc = cr.convert(d, "2026-12-30T00:00:00Z", "x", {"native": None, "python": None}, ["basic-db"], list(operations or {}), known or {})
    doc["summary"] = interop_result.summarize(doc["results"])
    return doc, {r["id"]: r for r in doc["results"]}


def waiver(rid, reason):
    return {rid: {"id": rid, "scope": "client@native", "upstream": "1", "evidence": "https://example.org", "reason": reason,
                  "note": "why", "reproduced": False}}


class Results(unittest.TestCase):
    def test_every_pair_has_a_result(self):
        doc, by_id = convert({})
        self.assertEqual(sorted(by_id), ["client.%s.%s.basic-db" % (c, s) for c in ("native", "python") for s in ("native", "python")])
        self.assertEqual(interop_result.problems(doc), [])
        self.assertEqual(interop_result.schema_errors(doc), [])

    def test_unsupported_and_missing_are_no_pass(self):
        doc, by_id = convert({("python", "native"): ("unsupported", "no such job"), ("native", "python"): None})
        self.assertEqual(by_id["client.python.native.basic-db"]["outcome"], "unsupported")
        self.assertEqual(by_id["client.native.python.basic-db"]["outcome"], "infra-error")
        self.assertEqual(len(interop_result.problems(doc)), 1)

    def test_a_waiver_is_for_exactly_its_reason(self):
        rid = "client.python.native.basic-db"
        doc, by_id = convert({("python", "native"): ("fail", "step 1")}, known=waiver(rid, "step 1"))
        self.assertEqual((by_id[rid]["outcome"], interop_result.problems(doc)), ("known-difference", []))
        doc, by_id = convert({("python", "native"): ("fail", "step 1; step 2")}, known=waiver(rid, "step 1"))
        self.assertEqual((by_id[rid]["outcome"], len(interop_result.problems(doc))), ("fail", 2))

    def test_a_waiver_that_no_longer_reproduces_fails(self):
        doc, _ = convert({}, known=waiver("client.python.native.basic-db", "step 1"))
        self.assertIn("stale waiver", interop_result.problems(doc)[0])


class Roles(unittest.TestCase):
    def test_clients_and_servers_can_differ(self):
        with tempfile.TemporaryDirectory() as d:
            doc = cr.convert(d, "2026-12-30T00:00:00Z", "x", {"native": None, "python": None, "java": None}, ["basic-db"], ["szl"], {},
                             clients=["native", "python", "java"], servers=["python"])
        self.assertEqual([r["id"] for r in doc["results"]],
                         ["client.%s.python.basic-db" % c for c in ("native", "python", "java")]
                         + ["agreement.python.szl" + s for s in ("", ".native-java", ".python-java")])
        self.assertEqual({r["outcome"] for r in doc["results"]}, {"infra-error"})


class Agreement(unittest.TestCase):
    def outcome(self, native, python):
        _, by_id = convert({}, {"szl": {"native": native, "python": python}})
        res = by_id["agreement.native.szl"]
        return res["outcome"], res.get("reason", "")

    def test_same_answer(self):
        self.assertEqual(self.outcome(document("native", "szl", result=SZL), document("python", "szl", result=SZL))[0], "pass")
        self.assertEqual(self.outcome(document("native", "szl", "refused"), document("python", "szl", "refused"))[0], "pass")

    def test_differences(self):
        got = self.outcome(document("native", "szl", result=SZL), document("python", "szl", result=dict(SZL, dataHex="0103")))
        self.assertEqual(got, ("fail", 'dataHex: native "0102", python "0103"'))
        got = self.outcome(document("native", "szl", "refused"), document("python", "szl", result=SZL))
        self.assertEqual(got, ("fail", "outcome: native refused, python success"))

    def test_nobody_answered_is_no_agreement(self):
        self.assertEqual(self.outcome(document("native", "szl", "timeout"), document("python", "szl", "timeout"))[0], "infra-error")
        self.assertEqual(self.outcome(document("native", "szl", result=SZL), None)[0], "infra-error")

    def test_only_padding_is_trimmed(self):
        a = document("native", "x", result={"orderCode": "6ES7 ", "n": 1})
        self.assertEqual(cr.differences({"a": a, "b": document("b", "x", result={"orderCode": "6ES7", "n": 1, "more": 2})}), [])
        self.assertEqual(len(cr.differences({"a": a, "b": document("b", "x", result={"orderCode": " 6ES7", "n": 1})})), 1)


class Lists(unittest.TestCase):
    def test_known_differences_name_existing_cases(self):
        known = cr.load_known(cr.ROOT / "tests" / "known-client-differences.tsv")
        cases = {r[0] for r in cr.rows(cr.ROOT / "tests" / "cases.tsv")}
        operations = {r[0] for r in cr.rows(cr.ROOT / "tests" / "client-operations.tsv")}
        for rid, k in known.items():
            suite, *_, last = rid.split(".")
            self.assertIn(last if suite == "client" else rid.split(".")[2], cases if suite == "client" else operations, rid)
            self.assertTrue(k["evidence"].startswith("https://") and k["note"], rid)


if __name__ == "__main__":
    unittest.main()
