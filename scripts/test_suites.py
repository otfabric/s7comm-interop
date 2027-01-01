#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Runs scripts/plus-interop.sh and scripts/interop-clients.sh without Docker.

scripts/fake_docker.py stands in for docker. Each image that is broken on purpose
must fail the run: a suite that stays green then is worth nothing.
"""

import json
import os
import socket
import subprocess
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fake_docker

ROOT = Path(__file__).resolve().parent.parent
FAKE = str(ROOT / "scripts" / "fake_docker.py")
CONFIRM = bytes.fromhex("0300000b06d00001000100")
ANSWER = bytes.fromhex("0300000802f08072")


def listen(listener, replies):
    """A server for the question without TLS: it sends one reply for a frame, and then closes."""
    while True:
        try:
            peer, _ = listener.accept()
        except OSError:
            return
        with peer:
            for reply in replies:
                peer.recv(4096)
                if reply:
                    peer.sendall(reply)


class Suite(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        ports = []
        for server, replies in (("java", [CONFIRM, b""]), ("plus-python", [CONFIRM, ANSWER])):
            listener = socket.create_server(("127.0.0.1", 0))
            thread = threading.Thread(target=listen, args=(listener, replies), daemon=True)
            thread.start()
            self.addCleanup(listener.close)
            ports.append("%s=%d" % (server, listener.getsockname()[1]))
        # Nothing that is set for a real run may reach this one.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("ADAPTER_IMAGE_", "FAKE_"))}
        self.env.update(DOCKER=FAKE, PROBE=FAKE, VERSION="local", FAKE_PORTS=",".join(ports), SERVERS="", FIXTURE="")

    def run_suite(self, script, adapters, **env):
        """(the exit code, the results by ID, what the script says)"""
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        out = folder / "results.json"
        env = dict(self.env, FAKE_STATE=str(folder), PLUS_REPORT_DIR=str(folder), CLIENT_REPORT_DIR=str(folder), **env)
        p = subprocess.run([str(ROOT / "scripts" / script), *adapters], env=env, capture_output=True, text=True)
        self.assertTrue(out.exists(), p.stderr)
        return p.returncode, {r["id"]: r for r in json.loads(out.read_text())["results"]}, p.stderr


class Plus(Suite):
    def test_one_fixture(self):
        code, results, log = self.run_suite("plus-interop.sh", ["java"], SERVERS="java", FIXTURE="session")
        self.assertEqual((code, {r["outcome"] for r in results.values()}), (0, {"pass"}), log)

    def test_the_whole_suite(self):
        code, results, log = self.run_suite("plus-interop.sh", [])
        self.assertEqual(code, 0, log)
        outcomes = [r["outcome"] for r in results.values()]
        self.assertEqual({o: outcomes.count(o) for o in set(outcomes)}, {"pass": 21, "unsupported": 12, "known-difference": 5})
        self.assertIn("without TLS", results["plus-tls.java.without-tls"]["reason"])

    def broken(self, *cases):
        """Each case is an image that is broken, its pair and fixture, and why that run fails."""
        def one(case):
            what, client, server, fixture, _ = case
            return self.run_suite("plus-interop.sh", [client], SERVERS=server, FIXTURE=fixture, FAKE_BREAK=what)

        with ThreadPoolExecutor(4) as pool:
            for (what, client, server, fixture, want), (code, results, log) in zip(cases, pool.map(one, cases)):
                with self.subTest(what):
                    silent = what.endswith("server-silent")
                    res = results["plus-tls.%s.without-tls" % server if silent else "plus.%s.%s.%s" % (client, server, fixture)]
                    self.assertEqual((code, res["outcome"]), (1, "fail"), log)
                    self.assertIn(want, res["reason"])

    def test_a_broken_server_fails_the_run(self):
        self.broken(
            ("plus-python:server-value", "java", "plus-python", "session", "want -1234"),
            ("plus-python:server-firmware", "java", "plus-python", "session", "device"),
            ("plus-python:server-dies", "java", "plus-python", "session", "no session"),
            ("plus-python:server-token", "java", "plus-python", "session", "does not list: the server does not declare plus.read"),
            ("java:server-value", "plus-python", "java", "session", "want -1234"),
            ("java:server-silent", "java", "java", "session", "does not log"))

    def test_a_broken_client_fails_the_run(self):
        self.broken(
            ("plus-python:client-ignores-pin", "plus-python", "java", "session", "success, want certificate-refused"),
            ("plus-python:client-unsupported", "plus-python", "java", "session", "the client declares plus.read: no way to read"),
            ("plus-python:client-token-and-unsupported", "plus-python", "java", "session", "does not list: step 3 read: no way to read"),
            ("plus-python:client-value", "plus-python", "java", "session", "want -1234"),
            ("plus-python:client-tls", "plus-python", "java", "session", "TLS version"),
            ("plus-python:client-steps", "plus-python", "java", "session", "steps, the fixture has"),
            ("plus-python:client-operation", "plus-python", "java", "scalars", "the client reports step"))

    def test_a_client_that_can_do_more_changes_the_list(self):
        self.broken(("java:client-can-do-more", "java", "plus-python", "type-by-number", "no longer unsupported"))

    def test_every_break_is_used(self):
        text = Path(__file__).read_text(encoding="utf-8")
        for what in fake_docker.BREAKS:
            self.assertIn(what + '"', text)


class Classic(Suite):
    REASON = "step 0 multi-read: read_multi_vars puts only byte items into one job"

    def outcome(self, status, reason="", fixture="multi-item-read", **env):
        code, results, _ = self.run_suite("interop-clients.sh", ["python"], FIXTURE=fixture,
                                          FAKE_JUDGED=json.dumps({"status": status, "reason": reason}), **env)
        res = results["client.python.python." + fixture]
        return code, res["outcome"], res.get("reason", "")

    def test_unsupported_only_where_it_is_expected(self):
        # This run has no pass, and a run without one proves nothing: only its result is looked at.
        self.assertEqual(self.outcome("unsupported", self.REASON)[1:], ("unsupported", self.REASON))
        for got, want in ((self.outcome("unsupported", self.REASON, FAKE_BREAK="python:client-declares-all"), "declares every token"),
                          (self.outcome("unsupported", "step 1 multi-read: no"), "another reason"),
                          (self.outcome("pass"), "no longer unsupported"),
                          (self.outcome("unsupported", "step 0 read: no", fixture="basic-db"), "declares every token")):
            self.assertEqual(got[:2], (1, "fail"))
            self.assertIn(want, got[2])
        self.assertEqual(self.outcome("pass", fixture="basic-db")[:2], (0, "pass"))


if __name__ == "__main__":
    unittest.main()
