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


def convert(judged, operations=None, known=None, expected=None, declared=()):
    """judged: (client, server) -> status and reason of basic-db; None leaves no judgement."""
    with tempfile.TemporaryDirectory() as d:
        for client in ("native", "python"):
            (Path(d) / (client + ".capabilities.json")).write_text(json.dumps({"client": list(declared)}))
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
        doc = cr.convert(d, "2026-12-30T00:00:00Z", "x", {"native": None, "python": None}, ["basic-db"], list(operations or {}), known or {},
                         expected=expected)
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
        doc, by_id = convert({("python", "native"): ("unsupported", "no such job"), ("native", "python"): None},
                             expected={"client.python.native.basic-db": "no such job"})
        self.assertEqual(by_id["client.python.native.basic-db"]["outcome"], "unsupported")
        self.assertEqual(by_id["client.native.python.basic-db"]["outcome"], "infra-error")
        self.assertEqual(len(interop_result.problems(doc)), 1)

    def test_unsupported_is_only_what_the_list_expects(self):
        rid, seen = "client.python.native.basic-db", {("python", "native"): ("unsupported", "no such job")}
        for expected, want in (({}, "does not list: no such job"), ({"client.python.python.basic-db": "no such job"}, "does not list"),
                               ({rid: "another"}, "another reason"), ({"client.*.python.basic-db": "no such job"}, "does not list")):
            doc, by_id = convert(seen, expected=expected)
            self.assertEqual(by_id[rid]["outcome"], "fail", expected)
            self.assertIn(want, by_id[rid]["reason"])
            self.assertTrue(interop_result.problems(doc))
        doc, by_id = convert(seen, expected={"client.*.native.basic-db": "no such job", "client.python.other.basic-db": "x"})
        # native passes there, which the list does not expect.
        self.assertEqual((by_id[rid]["outcome"], by_id["client.native.native.basic-db"]["outcome"]), ("unsupported", "fail"))

    def test_what_is_no_longer_unsupported_fails(self):
        rid = "client.python.native.basic-db"
        doc, by_id = convert({("python", "native"): ("fail", "step 1")}, known=waiver(rid, "step 1"), expected={rid: "no such job"})
        self.assertEqual(by_id[rid]["outcome"], "fail")
        self.assertNotIn("waiver", by_id[rid])
        self.assertEqual(convert({("python", "native"): None}, expected={rid: "x"})[1][rid]["outcome"], "infra-error")

    def test_a_client_can_do_what_it_declares(self):
        rid, tokens = "client.python.native.basic-db", ["area.db", "operation.read"]
        _, by_id = convert({("python", "native"): ("unsupported", "no such job")}, expected={rid: "no such job"}, declared=tokens)
        self.assertEqual(by_id[rid]["outcome"], "fail")
        self.assertIn("declares every token", by_id[rid]["reason"])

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

    def test_clients_that_cannot_ask_do_not_agree(self):
        unable = dict(document("native", "szl", "client-unsupported"), error="no call")
        for other in (unable, document("python", "szl", result=SZL)):
            outcome, reason = self.outcome(unable, dict(other, implementation=document("python", "szl")["implementation"]))
            self.assertEqual(outcome, "fail")
            self.assertIn("no way to ask: native", reason)

    def test_only_padding_is_trimmed(self):
        a = document("native", "x", result={"orderCode": "6ES7 ", "n": 1})
        self.assertEqual(cr.differences({"a": a, "b": document("b", "x", result={"orderCode": "6ES7", "n": 1, "more": 2})}), [])
        self.assertEqual(len(cr.differences({"a": a, "b": document("b", "x", result={"orderCode": " 6ES7", "n": 1})})), 1)


class Lists(unittest.TestCase):
    def test_only_the_java_client_may_leave_out_sbb_length(self):
        info = {k: 1 for k in ("number", "language", "flags", "mc7Size", "loadSize", "localData", "checksum", "version")}
        info.update({k: "" for k in ("type", "author", "family", "header")})
        try:
            import jsonschema  # noqa: F401
        except ImportError:
            self.skipTest("without jsonschema no document is checked against its schema")
        for client, result, want in (("java", info, 0), ("native", info, 1), ("python", info, 1), ("python", dict(info, sbbLength=1), 0)):
            doc = document(client, "block-info", result=result)
            self.assertEqual(len(cr.check_document.errors(doc, "client-result", client)), want, client)

    def test_the_expected_list_is_read(self):
        expected = cr.load_expected(cr.EXPECTED)
        self.assertEqual(cr.expectation(expected, "plus.java.java.type-by-number")[0], "plus.java.*.type-by-number")
        self.assertIsNone(cr.expectation(expected, "client.native.native.word-lengths"))

    def test_the_expected_list_names_each_result_once(self):
        spec = importlib.util.spec_from_file_location("validate_fixtures", os.path.join(HERE, "validate-fixtures.py"))
        validate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validate)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            for name in ("fixtures", "adapters"):
                (root / name).symlink_to(cr.ROOT / name)
            for ids, want in ((["client.python.*.basic-db", "client.java.*.basic-db", "plus.*.java.areas"], 0),
                              (["client.python.*.basic-db", "client.*.native.basic-db"], 1), (["plus.java.java.basic-db"], 1),
                              (["client.pyhton.*.basic-db"], 1), (["agreement.native.szl"], 1)):
                (root / "tests" / "expected-unsupported.tsv").write_text("".join("%s\treason\twhy\n" % i for i in ids))
                self.assertEqual(len(validate.expected_problems(root, {"basic-db"})), want, ids)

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
