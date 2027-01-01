// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2027 OT Fabric. Part of the java adapter of s7comm-interop; see ../../../../LICENSE.
package io.otfabric.s7interop;

import com.monindo.protocol.s7comm.S7Value;
import com.monindo.protocol.s7comm.client.S7Client;
import com.monindo.protocol.s7comm.client.plus.DataBlock;
import com.monindo.protocol.s7comm.client.plus.PlusLimits;
import com.monindo.protocol.s7comm.client.plus.S7PlusClient;
import com.monindo.protocol.s7comm.client.plus.SessionInfo;
import com.monindo.protocol.s7comm.client.plus.Symbol;
import com.monindo.protocol.s7comm.client.plus.SymbolResult;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** The client role for S7comm-plus: over TLS, with a pinned certificate, without a password. It only reads. */
final class PlusClient {

    private PlusClient() {
    }

    static int run(Client.Target t, Map<String, String> options) {
        String pin = options.getOrDefault("pin", "");
        if (!pin.matches("[0-9a-f]{64}")) {
            throw new Main.UsageException("--pin is not the SHA-256 of a certificate, 64 lower-case hexadecimal digits");
        }
        Map<String, Object> fixture = Client.fixture(options.get("fixture"), "s7comm-interop-plus-fixture");
        Map<String, Object> doc = new LinkedHashMap<>();
        doc.put("schemaVersion", "1.0");
        doc.put("document", "plus-client-result");
        doc.put("implementation", About.implementation());
        doc.put("operation", "plus-run-fixture");
        doc.put("target", Map.of("host", t.host(), "port", t.port()));
        doc.put("fixture", Json.text(fixture, "id"));
        List<Object> steps = new ArrayList<>();
        int code = Client.note(doc, () -> {
            S7PlusClient[] client = {open(t, pin)};
            try {
                int index = 0;
                for (Map<String, Object> e : Json.objects(fixture, "expectations")) {
                    Map<String, Object> step = new LinkedHashMap<>();
                    step.put("index", index++);
                    step.put("operation", e.get("operation"));
                    steps.add(step);
                    Client.note(step, () -> step(t, pin, client, e, step));
                }
            } finally {
                client[0].close();
            }
        });
        doc.put("steps", steps);
        System.out.println(Json.write(doc));
        return code;
    }

    private static S7PlusClient open(Client.Target t, String pin) {
        PlusLimits d = PlusLimits.defaults();
        // The weakest protection of a session stays the default of the library: TLS.
        S7PlusClient client = S7PlusClient.builder(t.host()).port(t.port()).trustCertificate(pin)
                .limits(new PlusLimits(t.timeout(), t.timeout(), t.timeout(), d.answerOctets(), d.queuedRequests(),
                        d.listedSymbols(), d.browseStep(), d.subscriptions(), d.quietCheck()))
                .build();
        try {
            S7Client.await(client.connect());
            return client;
        } catch (RuntimeException e) {
            client.close();
            throw e;
        }
    }

    private static void step(Client.Target t, String pin, S7PlusClient[] client, Map<String, Object> e, Map<String, Object> step) {
        switch (Json.text(e, "operation")) {
            case "session" -> {
                SessionInfo i = S7Client.await(client[0].connect());
                step.put("device", i.device());
                step.put("tlsVersion", i.tlsVersion());
                step.put("certificateSha256", i.certificateSha256());
            }
            case "access-level" -> step.put("access", switch (S7Client.await(client[0].connect()).access()) {
                case FULL -> "full";
                case READ -> "read";
                case HMI -> "hmi";
                case NONE -> "none";
                case UNKNOWN -> "unknown";
            });
            case "wrong-certificate" -> {
                String other = (pin.charAt(0) == '0' ? "1" : "0") + pin.substring(1);
                open(t, other).close();
            }
            case "reconnect" -> {
                client[0].close();
                client[0] = open(t, pin);
            }
            case "list-blocks" -> step.put("blocks", S7Client.await(client[0].dataBlocks()).stream()
                    .map(PlusClient::block).toList());
            case "browse" -> {
                List<Object> members = new ArrayList<>();
                for (Symbol s : S7Client.await(client[0].symbols())) {
                    members(s, members);
                }
                step.put("members", members);
            }
            case "read" -> step.put("values", values(client[0], names(e)));
            case "concurrent-read" -> concurrent(t, pin, e, step);
            case "type-by-number" -> throw new Client.Unsupported("the library asks for all types at once, never for one");
            default -> throw new Client.Unsupported("unknown fixture operation");
        }
    }

    private static Map<String, Object> block(DataBlock b) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("number", b.number());
        m.put("name", b.name());
        return m;
    }

    private static List<String> names(Map<String, Object> e) {
        return Json.objects(e, "values").stream().map(v -> Json.text(v, "name")).toList();
    }

    /** One entry for each element, as the other client has them: the library has one for an array. */
    private static void members(Symbol s, List<Object> to) {
        List<String> names = List.of("");
        for (Symbol.Dimension d : s.dimensions()) {
            List<String> longer = new ArrayList<>();
            for (String n : names) {
                for (int i = 0; i < d.count(); i++) {
                    longer.add(n + (n.isEmpty() ? "" : ",") + (d.first() + i));
                }
            }
            names = longer;
        }
        for (String n : names) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("name", s.name() + (s.dimensions().isEmpty() ? "" : "[" + n + "]"));
            m.put("type", s.type().name());
            to.add(m);
        }
    }

    private static List<Object> values(S7PlusClient client, List<String> names) {
        List<Object> values = new ArrayList<>();
        for (SymbolResult r : S7Client.await(client.readAll(names))) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("name", r.name());
            Client.note(m, () -> {
                if (r.failure().isPresent()) {
                    throw r.failure().get();
                }
                S7Value v = r.value();
                m.put("value", Values.json(v, v.count() != 1));
            });
            values.add(m);
        }
        return values;
    }

    private static void concurrent(Client.Target t, String pin, Map<String, Object> e, Map<String, Object> step) {
        int count = Json.number(e, "clients", 2);
        List<Future<List<Object>>> running = new ArrayList<>();
        try (ExecutorService pool = Executors.newFixedThreadPool(count)) {
            for (int i = 0; i < count; i++) {
                running.add(pool.submit(() -> {
                    try (S7PlusClient own = open(t, pin)) {
                        return values(own, names(e));
                    }
                }));
            }
        }
        List<Object> clients = new ArrayList<>();
        for (Future<List<Object>> f : running) {
            if (f.state() != Future.State.SUCCESS) {
                throw f.exceptionNow() instanceof RuntimeException r ? r : new IllegalStateException(f.exceptionNow());
            }
            clients.add(f.resultNow());
        }
        step.put("clients", clients);
    }
}
