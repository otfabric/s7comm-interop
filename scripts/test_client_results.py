#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tests of scripts/client-results.py that need no Docker."""

import contextlib
import importlib.util
import io
import itertools
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fake_docker
import interop_result

HERE = os.path.dirname(os.path.abspath(__file__))


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


cr = module("client-results")

SZL = {"id": 17, "index": 0, "recordLength": 2, "recordCount": 1, "dataHex": "0102"}


def document(client, operation, outcome="success", result=None):
    doc = {"schemaVersion": "1.0", "document": "client-result", "operation": operation, "outcome": outcome,
           "implementation": {"name": client, "adapterVersion": "0", "upstream": "x", "upstreamVersion": "1", "independentEngine": True},
           "target": {"host": "h", "port": 102, "rack": 0, "slot": 2}}
    if result is not None:
        doc["result"] = result
    return doc


def convert(judged, operations=None, known=None, expected=None, declared=(), refusals=None):
    """judged: (client, server) -> status and reason of basic-db; None leaves no judgement.

    declared has made-up tokens, so the comparison with tests/capabilities.tsv is off: Whole tests it."""
    with tempfile.TemporaryDirectory() as d, mock.patch.object(cr, "capability_results", lambda *_: []):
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
                         expected=expected, refusals=refusals)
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
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cr, "capability_results", lambda *_: []):
            doc = cr.convert(d, "2026-12-30T00:00:00Z", "x", {"native": None, "python": None, "java": None}, ["basic-db"], ["szl"], {},
                             clients=["native", "python", "java"], servers=["python"])
        self.assertEqual([r["id"] for r in doc["results"]],
                         ["client.%s.python.basic-db" % c for c in ("native", "python", "java")]
                         + ["agreement.python.szl" + s for s in ("", ".native-java", ".python-java")])
        self.assertEqual({r["outcome"] for r in doc["results"]}, {"infra-error"})


class Agreement(unittest.TestCase):
    def outcome(self, native, python, **kw):
        _, by_id = convert({}, {"szl": {"native": native, "python": python}}, **kw)
        res = by_id["agreement.native.szl"]
        return res["outcome"], res.get("reason", "")

    def test_same_answer(self):
        self.assertEqual(self.outcome(document("native", "szl", result=SZL), document("python", "szl", result=SZL))[0], "pass")

    def test_the_same_refusal_is_only_right_where_it_is_expected(self):
        refused = (document("native", "szl", "refused"), document("python", "szl", "refused"))
        for refusals, want in (({("szl", "*"): "refused"}, ""), ({("szl", "native"): "refused", ("szl", "python"): "refused"}, ""),
                               ({}, "every client sees refused, and expected-refusals.tsv does not list that"),
                               ({("szl", "python"): "refused"}, "does not list that"), ({("blocks", "*"): "refused"}, "does not list that"),
                               ({("szl", "*"): "protocol-failure"}, "lists protocol-failure for it")):
            outcome, reason = self.outcome(*refused, refusals=refusals)
            self.assertEqual(outcome, "fail" if want else "pass", refusals)
            self.assertIn(want, reason)
        success = (document("native", "szl", result=SZL), document("python", "szl", result=SZL))
        self.assertEqual(self.outcome(*success, refusals={("szl", "*"): "refused"}),
                         ("fail", "every client sees success, and expected-refusals.tsv lists refused for it"))

    def test_an_empty_result_is_no_agreement(self):
        empty = (document("native", "szl", result={}), document("python", "szl", result={}))
        with mock.patch.object(cr.check_document, "errors", lambda *_: []):  # its schema refuses it as well
            self.assertEqual(self.outcome(*empty), ("fail", "the clients report no field that both have"))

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

    def test_an_unsupported_agreement_can_be_listed(self):
        unable = [dict(document(c, "szl", "client-unsupported"), error="no call") for c in ("native", "python")]
        expected = {"agreement.*.szl": "no way to ask: native, python"}
        self.assertEqual(self.outcome(*unable, expected=expected)[0], "unsupported")
        agreed = (document("native", "szl", result=SZL), document("python", "szl", result=SZL))
        self.assertIn("no longer unsupported", self.outcome(*agreed, expected=expected)[1])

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
        validate = module("validate-fixtures")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "fixtures").symlink_to(cr.ROOT / "fixtures")
            for name in ("client-operations.tsv", "plus-cases.tsv"):
                (root / "tests" / name).write_text((cr.ROOT / "tests" / name).read_text())
            for ids, want in ((["client.python.*.basic-db", "client.java.*.basic-db", "plus.*.java.areas"], 0),
                              (["client.python.*.basic-db", "client.*.native.basic-db"], 1), (["plus.java.java.basic-db"], 1),
                              (["client.pyhton.*.basic-db"], 1), (["agreement.native.szl"], 1),
                              (["plus.native.python.session"], 1), (["client.plus-python.*.basic-db"], 1),
                              (["client.otfabric.*.basic-db"], 1), (["client.*.otfabric.basic-db"], 0), (["nope.*.*.basic-db"], 1),
                              (["agreement.*.state", "agreement.otfabric.state.native-java", "agreement.*.blocks.native-java"], 0),
                              (["agreement.*.state.native-pyton"], 1), (["agreement.plus-python.state"], 1)):
                (root / "tests" / "expected-unsupported.tsv").write_text("".join("%s\treason\twhy\n" % i for i in ids))
                self.assertEqual(len(validate.expected_problems(root, {"basic-db"})), want, ids)
            for row in ("client.java.java.session\treason", "client.java.java.session reason why"):
                (root / "tests" / "expected-unsupported.tsv").write_text(row + "\n")
                self.assertEqual(len(validate.expected_problems(root, {"basic-db"})), 1, row)
            good = "state\totfabric\trefused\twhy\n"
            for text, want in ((good, 0), (good + good, 1), (good + "state\t*\trefused\twhy\n", 1), ("state\tjava\ttimeout\twhy\n", 1),
                               ("nope\tjava\trefused\twhy\n", 1), ("state\tplus-python\trefused\twhy\n", 1), ("state\tjava\trefused\n", 1)):
                (root / "tests" / "expected-refusals.tsv").write_text(text)
                self.assertEqual(len(validate.refusal_problems(root)), want, text)
            cases = (root / "tests" / "plus-cases.tsv").read_text()
            lines = [line for line in cases.splitlines(True) if not line.startswith("#")]
            for text, want in ((cases, 0), (cases + lines[0], 1), ("".join(lines[1:]), 1), (cases + "gone\tplus.read\tx\n", 1),
                               (cases.replace("plus.session", "plus.read", 1), 1)):
                (root / "tests" / "plus-cases.tsv").write_text(text)
                self.assertEqual(len(validate.plus_case_problems(root)), want, text)

    def test_a_fixture_that_writes_looks_at_every_value(self):
        validate = module("validate-fixtures")
        path = validate.ROOT / "fixtures" / "s7commplus" / "write-structures.json"
        text = path.read_text(encoding="utf-8")
        self.assertEqual(validate.write_problems(json.loads(text)), [])

        def changed(change):
            fixture = json.loads(text)
            change(fixture, fixture["expectations"])
            return "; ".join(validate.write_problems(fixture))

        def forget(name):
            def change(fixture, steps):
                for s in steps:
                    if "values" in s:
                        s["values"] = [v for v in s["values"] if v["name"] != name]
            return change

        for change, want in (
                (lambda f, s: s[2]["values"][0].update(value=5), "step 2 expects other values than the writes before it leave"),
                (lambda f, s: s[2]["values"].pop(0), "step 2 expects other values"),
                (forget("Line.BindingMarker[4]"), "step 0 reads other values than the blocks have"),
                (lambda f, s: s.pop(2), "step 2 writes before the values are read again"),
                (lambda f, s: s.pop(), "the values are not read after the last write"),
                (lambda f, s: s.pop(0), "it starts with a read, and then writes"),
                (lambda f, s: f.update(schemaVersion="1.0"), "writes need schemaVersion 1.1"),
                (lambda f, s: f["requires"].remove("plus.write"), "writes need schemaVersion 1.1 and plus.write"),
                (lambda f, s: f["server"]["writable"].append("Line.Gone"), "writable has Line.Gone, which no block has"),
                (lambda f, s: f["server"]["writable"].append("Line.BindingMarker[1]"), "unlisted is for the refusal"),
                (lambda f, s: f["server"]["writable"].remove("Line.Count"), "writes Line.Count, which is not writable"),
                (lambda f, s: f["server"].update(writeFaults=[{"name": "Line.Count", "fault": "no-answer", "stored": True}]),
                 "expects success, and the fault of Line.Count gives timeout"),
                (lambda f, s: f["server"].update(writeFaults=[{"name": "Line.Speeds[1]", "fault": "disconnect", "stored": True}]),
                 "writeFaults has Line.Speeds[1], which is not writable"),
                (lambda f, s: s[1].update(outcome="timeout"), "step 1 expects timeout, and the fault of Line.Speeds[2] gives None")):
            self.assertIn(want, changed(change))

    def test_the_suites_are_those_of_the_makefile(self):
        text = (cr.ROOT / "Makefile").read_text()
        adapters, more, plus = (re.search(r"^%s \?= (.*)$" % n, text, re.M)[1] for n in ("ADAPTERS", "CLASSIC_ADAPTERS", "PLUS_ADAPTERS"))
        classic = tuple(more.replace("$(ADAPTERS)", adapters).split())
        self.assertEqual(cr.SUITES, {"client": (classic, classic + ("otfabric",)), "plus": (tuple(plus.split()),) * 2})

    def test_known_differences_name_existing_cases(self):
        known = cr.load_known(cr.ROOT / "tests" / "known-client-differences.tsv")
        cases = {r[0] for r in cr.rows(cr.ROOT / "tests" / "cases.tsv")}
        operations = {r[0] for r in cr.rows(cr.ROOT / "tests" / "client-operations.tsv")}
        for rid, k in known.items():
            suite, *_, last = rid.split(".")
            self.assertIn(last if suite == "client" else rid.split(".")[2], cases if suite == "client" else operations, rid)
            self.assertTrue(k["evidence"].startswith("https://") and k["note"], rid)


class Whole(unittest.TestCase):
    """client-results.py on the reports of a whole run, made up from the lists in tests/."""

    CLIENTS = ("native", "python", "java")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.reports, self.edited = Path(folder.name), {}
        self.cases = [r[0] for r in cr.rows(cr.ROOT / "tests" / "cases.tsv")]
        self.operations = {r[0]: r[1].split()[0] for r in cr.rows(cr.ROOT / "tests" / "client-operations.tsv")}
        known = cr.load_known(cr.ROOT / "tests" / "known-client-differences.tsv")
        expected, refusals = cr.load_expected(cr.EXPECTED), cr.load_refusals(cr.REFUSALS)
        for client, server in itertools.product(self.CLIENTS, self.CLIENTS + ("otfabric",)):
            self.write(client + ".capabilities.json", fake_docker.capabilities(client))
            (self.reports / ("%s-%s" % (client, server))).mkdir()
            for case in self.cases:
                rid = "client.%s.%s.%s" % (client, server, case)
                entry = cr.expectation(expected, rid)
                judged = {"status": "unsupported", "reason": entry[1]} if entry else {
                    "status": "fail", "reason": known[rid]["reason"]} if rid in known else {"status": "pass"}
                self.write("%s-%s/%s.json" % (client, server, case), document(client, "run-fixture", result={"fixture": case, "steps": []}))
                self.write("%s-%s/%s.judged" % (client, server, case), judged)
            for name, operation in self.operations.items():
                seen = refusals.get((name, server), refusals.get((name, "*"), "success"))
                doc = document(client, operation, seen, {"value": 1})
                # What a known difference says that this client sees: "version: java \"3\", native \"32\"; ..."
                for rid, k in known.items():
                    if rid.split(".")[:3] == ["agreement", server, name]:
                        for field, values in re.findall(r"(\w+): ((?:\w+ (?:\"[^\"]*\"|[\w-]+)(?:, )?)+)", k["reason"]):
                            value = dict(re.findall(r"(\w+) (\"[^\"]*\"|[\w-]+)", values)).get(client)
                            if value and field == "outcome":
                                doc["outcome"] = value
                            elif value:
                                doc["result"][field] = json.loads(value)
                if doc["outcome"] != "success":
                    del doc["result"]
                self.write("%s-%s/op-%s.json" % (client, server, name), doc)

    def write(self, name, doc):
        (self.reports / name).write_text(json.dumps(doc))

    def edit(self, server, name, clients=CLIENTS, **fields):
        for client in clients:
            path = "%s-%s/op-%s.json" % (client, server, name)
            self.edited.setdefault(path, (self.reports / path).read_text())
            doc = dict(json.loads(self.edited[path]), **fields)
            if doc["outcome"] != "success":
                doc.pop("result", None)
            self.write(path, doc)

    def undo(self):
        for path, text in self.edited.items():
            (self.reports / path).write_text(text)

    def main(self, servers=CLIENTS, clients=CLIENTS):
        """(exit code, the failures by ID, the summary)"""
        implementation = lambda adapter, *_, **__: {"name": adapter, "version": "1", "independent": True}  # noqa: E731
        with mock.patch.object(cr.report_to_results, "implementation", implementation), mock.patch.object(
                cr.check_document, "errors", lambda doc, kind, name: cr.check_document.pinned(doc, name) if kind == "capabilities" else []
        ), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = cr.main([str(self.reports), "2027-01-01T00:00:00Z", "x", ",".join(a + "=x" for a in self.CLIENTS),
                            "--clients", ",".join(clients), "--servers", ",".join(servers), *self.cases])
        doc = json.loads((self.reports / "results.json").read_text())
        self.assertEqual(interop_result.schema_errors(doc), [])
        return code, {r["id"]: r["reason"] for r in doc["results"] if r["outcome"] == "fail"}, doc["summary"]

    def test_as_it_is(self):
        code, failed, summary = self.main()
        self.assertEqual((code, failed), (0, {}))
        self.assertEqual({k: v for k, v in summary.items() if v}, {"pass": 268, "unsupported": 15, "known-difference": 14})
        self.assertEqual(self.main(servers=("otfabric",))[:2], (0, {}))
        self.assertEqual(self.main(servers=("native", "python"), clients=("native", "python"))[:2], (0, {}))

    def test_a_server_that_loses_a_service_fails_the_run(self):
        pairs = ("", ".native-java", ".python-java")
        for name in self.operations:
            for outcome in ("refused", "protocol-failure"):
                if name in ("szl-missing", "block-info-missing"):
                    continue
                self.undo()
                self.edit("python", name, outcome=outcome)
                code, failed, _ = self.main()
                self.assertEqual(code, 1)
                self.assertEqual(set(failed), {"agreement.python.%s%s" % (name, p) for p in pairs}, outcome)
                self.assertIn("every client sees %s" % outcome, failed["agreement.python." + name])

    def test_a_listed_refusal_that_succeeds_fails_the_run(self):
        for (name, server), outcome in cr.load_refusals(cr.REFUSALS).items():
            server = "java" if server == "*" else server
            self.undo()
            self.edit(server, name, outcome="success", result={"value": 1})
            code, failed, _ = self.main(servers=(server,))
            self.assertEqual(code, 1)
            self.assertIn("expected-refusals.tsv lists %s for it" % outcome, " ".join(failed.values()), name)

    def test_client_unsupported_for_an_operation_that_is_declared_fails_the_run(self):
        for clients in (self.CLIENTS, ("java",)):
            self.undo()
            self.edit("native", "state", clients, outcome="client-unsupported", error="x")
            code, failed, _ = self.main()
            self.assertEqual(code, 1)
            self.assertIn("declares state in clientOperations", failed["agreement.native.state.native-java"])

    def test_an_empty_success_fails_the_run(self):
        self.edit("native", "state", result={})
        self.assertIn("agreement.native.state", self.main()[1])

    def test_other_tokens_fail_the_run(self):
        doc = fake_docker.capabilities("python")
        doc["client"] = doc["client"][1:] + ["operation.new"]
        self.write("python.capabilities.json", doc)
        code, failed, _ = self.main()
        self.assertEqual(code, 1)
        self.assertIn("client no longer has area.db", failed["capabilities.python"])
        self.assertIn("client has a new operation.new", failed["capabilities.python"])

    def test_a_row_that_matches_nothing_fails_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            expected, refusals = Path(d) / "expected-unsupported.tsv", Path(d) / "expected-refusals.tsv"
            expected.write_text(cr.EXPECTED.read_text() + "client.java.*.nothing\tx\ty\nclient.plus-python.*.basic-db\tx\ty\n"
                                + "agreement.native.nothing.native-java\tx\ty\n")
            refusals.write_text(cr.REFUSALS.read_text() + "nothing\tjava\trefused\tx\nnothing\totfabric\trefused\tx\n")
            with mock.patch.object(cr, "EXPECTED", expected), mock.patch.object(cr, "REFUSALS", refusals):
                code, failed, _ = self.main()
        self.assertEqual((code, set(failed)), (1, {"client.java.any.nothing", "client.plus-python.any.basic-db",
                                                   "agreement.native.nothing.native-java", "agreement.java.nothing"}))


if __name__ == "__main__":
    unittest.main()
