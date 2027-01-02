// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2027 OT Fabric. Part of the java adapter of s7comm-interop; see ../../../../LICENSE.
package io.otfabric.s7interop;

import com.monindo.protocol.s7comm.CpuIdentity;
import com.monindo.protocol.s7comm.S7Address;
import com.monindo.protocol.s7comm.S7Area;
import com.monindo.protocol.s7comm.S7Data;
import com.monindo.protocol.s7comm.S7Type;
import com.monindo.protocol.s7comm.S7Value;
import com.monindo.protocol.s7comm.diagnostics.DiagnosticEvent;
import com.monindo.protocol.s7comm.server.AccessPolicy;
import com.monindo.protocol.s7comm.server.S7Memory;
import com.monindo.protocol.s7comm.server.S7Server;
import com.monindo.protocol.s7comm.server.plus.S7PlusServer;
import com.monindo.protocol.s7comm.server.plus.SymbolMemory;
import com.monindo.protocol.s7comm.server.plus.SymbolWrite;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.SecureRandom;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.CountDownLatch;
import java.util.function.Supplier;

/** The server role: serves the fixture of SNAP_INTEROP_FIXTURE until SIGTERM. */
final class Server {

    private static final Map<String, S7Area> AREAS = Map.of("db", S7Area.DATA_BLOCK, "markers", S7Area.MARKERS,
            "inputs", S7Area.INPUTS, "outputs", S7Area.OUTPUTS);

    /** A server that is not started yet. */
    private record Ready(AutoCloseable server, Start start, Supplier<List<Object>> areas, Map<String, Object> facts) {
    }

    private interface Start {
        void run() throws IOException;
    }

    private Server() {
    }

    static S7Area area(Map<String, Object> area) {
        S7Area a = AREAS.get(Json.text(area, "type"));
        if (a == null) {
            throw new IllegalArgumentException("unknown area " + area.get("type"));
        }
        return a;
    }

    private static String env(String name, String absent) {
        String v = System.getenv(name);
        return v == null || v.isEmpty() ? absent : v;
    }

    static int run() throws InterruptedException {
        String id = "unknown";
        Ready ready = null;
        Map<String, Object> about;
        Path state = Path.of(env("SNAP_INTEROP_STATE_PATH", "/run/snap-interop/state.json"));
        try {
            int port = Integer.parseInt(env("SNAP_INTEROP_PORT", "102"));
            if (port < 1 || port > 65535) {
                throw new IllegalArgumentException("SNAP_INTEROP_PORT is not 1 to 65535");
            }
            InetSocketAddress bind = new InetSocketAddress(env("SNAP_INTEROP_LISTEN_ADDRESS", "0.0.0.0"), port);
            Map<String, Object> fixture = Json.object(Json.parse(Files.readString(Path.of(
                    env("SNAP_INTEROP_FIXTURE", "/fixtures/basic-db.compiled.json")))));
            boolean plus = "s7comm-interop-plus-fixture".equals(fixture.get("format"));
            if (!plus && !"snap-interop-compiled-fixture".equals(fixture.get("format"))) {
                throw new IllegalArgumentException("not a fixture of this harness");
            }
            about = plus ? fixture : Json.object(fixture.get("fixture"));
            id = Json.text(about, "id");
            Map<String, Object> loaded = new LinkedHashMap<>();
            loaded.put("suite", plus ? "s7commplus" : "classic");
            if (!plus) {
                loaded.put("compiled_sha256", about.get("compiledSha256"));
            }
            About.log("info", "fixture_loaded", id, loaded);
            ready = plus ? plus(bind, fixture) : classic(bind, fixture);
            snapshot(state, about, "starting", ready);
            About.log("info", "server_starting", id, Map.of("listen_address", bind.getHostString(), "port", port));
            ready.start().run();
            snapshot(state, about, "ready", ready);
            Map<String, Object> facts = new LinkedHashMap<>(Map.of("port", port));
            facts.putAll(ready.facts());
            About.log("info", "server_ready", id, facts);
        } catch (Exception e) {
            About.log("error", "fatal_error", id, Map.of("error", String.valueOf(e.getMessage() == null ? e : e.getMessage())));
            return Main.FAIL;
        }
        CountDownLatch stop = new CountDownLatch(1);
        CountDownLatch stopped = new CountDownLatch(1);
        // On SIGTERM the JVM runs its hooks and then ends with 143; the hook ends it with 0 when all went well.
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            stop.countDown();
            try {
                stopped.await();
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            Runtime.getRuntime().halt(Main.OK);
        }));
        while (!stop.await(500, java.util.concurrent.TimeUnit.MILLISECONDS)) {
            quietly(state, about, "ready", ready);
        }
        About.log("info", "server_stopping", id, Map.of());
        try {
            ready.server().close();
        } catch (Exception e) {
            About.log("error", "stop_failed", id, Map.of("error", String.valueOf(e)));
        }
        quietly(state, about, "stopped", ready);
        About.log("info", "server_stopped", id, Map.of());
        stopped.countDown();
        Thread.sleep(Long.MAX_VALUE); // The hook ends the process.
        return Main.OK;
    }

    // --- classic ---

    private static Ready classic(InetSocketAddress bind, Map<String, Object> fixture) {
        List<Map<String, Object>> areas = Json.objects(fixture, "areas");
        S7Memory.Builder memory = S7Memory.builder();
        AccessPolicy.Builder policy = AccessPolicy.builder();
        for (Map<String, Object> a : areas) {
            S7Area area = area(a);
            int db = Json.number(a, "number", 0);
            int size = Json.number(a, "size", 0);
            boolean writable = switch (Json.text(a, "access")) {
                case "read-write" -> true;
                case "read-only" -> false;
                default -> throw new IllegalArgumentException("unknown access " + a.get("access"));
            };
            if (area == S7Area.DATA_BLOCK) {
                memory.dataBlock(db, size);
                if (writable) {
                    policy.allowDataBlock(db);
                }
            } else {
                memory.area(area, size);
                if (writable) {
                    policy.allowArea(area);
                }
            }
        }
        S7Memory m = memory.build();
        for (Map<String, Object> a : areas) {
            byte[] octets = Base64.getDecoder().decode(Json.text(a, "dataBase64"));
            if (octets.length != Json.number(a, "size", 0)) {
                throw new IllegalArgumentException("an area has data of another size");
            }
            m.set(whole(a), S7Value.bytes(S7Data.of(octets)));
        }
        int pdu = Json.number(Json.object(fixture.get("server")), "pduSize", 480);
        if (pdu != 480) {
            throw new IllegalArgumentException("only a PDU size of 480, the default of the library, is served");
        }
        // The CPU is made up. So are the answers to the engineering operations, by the library.
        S7Server server = S7Server.builder(bind).memory(m).policy(policy.build())
                .identity(new CpuIdentity("6ES7 315-2EH14-0AB0", "3.2.6", "s7comm-interop", "java", "simulator", "", "")).build();
        return new Ready(server, server::start, () -> {
            List<Object> l = new ArrayList<>();
            for (Map<String, Object> a : areas) {
                Map<String, Object> o = new LinkedHashMap<>(a);
                o.put("dataBase64", Base64.getEncoder().encodeToString(m.get(whole(a)).asData().bytes()));
                l.add(o);
            }
            return l;
        }, Map.of("upstream_version", System.getProperty("s7interop.version", "unknown")));
    }

    private static S7Address whole(Map<String, Object> a) {
        return S7Address.octets(area(a), Json.number(a, "number", 0), 0, Json.number(a, "size", 0));
    }

    // --- S7comm-plus, over TLS only ---

    private static Ready plus(InetSocketAddress bind, Map<String, Object> fixture) {
        Map<String, Object> cpu = Json.object(fixture.get("server"));
        SymbolMemory.Builder memory = SymbolMemory.builder();
        Map<String, Object> values = new LinkedHashMap<>();
        for (Map<String, Object> b : Json.objects(cpu, "blocks")) {
            if (b.containsKey("recordedType")) {
                throw new IllegalArgumentException("this server cannot replay a recorded type (plus.recorded-types)");
            }
            String name = Json.text(b, "name");
            memory.dataBlock(Json.number(b, "number", 0), name, m -> members(m, Json.objects(b, "members")));
            values(name + ".", Json.objects(b, "members"), values);
        }
        for (Map<String, Object> t : Json.objects(cpu, "tags")) {
            memory.tags(area(Json.object(t.get("area"))), m -> members(m, Json.objects(t, "members")));
            values("", Json.objects(t, "members"), values);
        }
        SymbolMemory m = memory.build();
        values.forEach((name, v) -> m.set(name, (S7Value) v));
        Writable writable = Writable.of(fixture, m);
        // "1;6ES7 512-1DK01-0AB0 ;V2.9": the library makes this text itself, from the order number and the firmware.
        String[] device = Json.text(cpu, "device").split(";");
        S7PlusServer.Builder builder = S7PlusServer.builder(bind).memory(m).identity(new CpuIdentity(device[1].strip(),
                device[2].substring(1) + ".0", "", "s7comm-interop", "", "", "")).certificateName("localhost").diagnostics(e -> refusal(Json.text(fixture, "id"), e));
        if (!writable.names().isEmpty()) {
            AccessPolicy.Builder policy = AccessPolicy.builder();
            for (Map<String, Object> b : Json.objects(cpu, "blocks")) {
                if (writable.names().stream().anyMatch(n -> n.startsWith(Json.text(b, "name") + "."))) {
                    policy.allowDataBlock(Json.number(b, "number", 0));
                }
            }
            // The library decides for a whole block. The handler decides for one value: what the fixture lists.
            builder.policy(policy.build()).writeHandler(w -> writable.decide(Json.text(fixture, "id"), m, w),
                    writable.faults().isEmpty() ? Duration.ofSeconds(2) : Duration.ofHours(1));
        }
        int level = Json.number(cpu, "accessLevel", 0);
        if (level == 4) {
            // No client can log in: the password is random and told to nobody. It makes the server refuse what it guards.
            char[] secret = new char[24];
            SecureRandom random = new SecureRandom();
            for (int i = 0; i < secret.length; i++) {
                secret[i] = (char) ('a' + random.nextInt(26));
            }
            builder.password(secret);
        } else if (level != 0) {
            throw new IllegalArgumentException("this server has the access levels 0 and 4 only");
        }
        S7PlusServer server = builder.build();
        return new Ready(server, server::start, List::of, Map.of("certificate_sha256", server.certificateSha256(),
                "tls", "required", "upstream_version", System.getProperty("s7interop.version", "unknown")));
    }

    /** The values that the fixture lists as writable, and those of them whose write gets no answer: name -> stored or not. */
    private record Writable(Set<String> names, Map<String, Boolean> faults) {

        static Writable of(Map<String, Object> fixture, SymbolMemory memory) {
            Map<String, Object> cpu = Json.object(fixture.get("server"));
            Set<String> names = new java.util.TreeSet<>();
            if (cpu.get("writable") instanceof List<?> l) {
                l.forEach(n -> names.add((String) n));
            }
            names.forEach(memory::get); // Refuses a name that the fixture does not declare.
            Map<String, Boolean> faults = new LinkedHashMap<>();
            for (Map<String, Object> f : Json.objects(cpu, "writeFaults")) {
                if (!Json.text(f, "fault").equals("no-answer")) {
                    throw new IllegalArgumentException("this server cannot end one connection (plus.write-disconnect)");
                }
                if (!names.contains(Json.text(f, "name"))) {
                    throw new IllegalArgumentException("writeFaults has " + f.get("name") + ", which is not writable");
                }
                faults.put(Json.text(f, "name"), !Boolean.FALSE.equals(f.get("stored")));
            }
            return new Writable(names, faults);
        }

        CompletionStage<Boolean> decide(String id, SymbolMemory memory, SymbolWrite w) {
            Boolean stored = faults.getOrDefault(w.name(), names.contains(w.name()));
            About.log("info", "write_asked", id, Map.of("name", w.name(), "stored", stored));
            if (!faults.containsKey(w.name())) {
                return CompletableFuture.completedFuture(stored);
            }
            if (stored) {
                memory.set(w.name(), w.value());
            }
            About.log("info", "write_fault", id, Map.of("name", w.name(), "fault", "no-answer"));
            return new CompletableFuture<>(); // Never decided, so the library never answers.
        }
    }

    /** Logs what the library refuses, in its own words. The suite looks there for the reason of a closed connection. */
    private static void refusal(String id, DiagnosticEvent e) {
        if (e.type() == DiagnosticEvent.Type.SECURITY_REFUSED) {
            About.log("warn", "security_refused", id, Map.of("detail", e.detail()));
        }
    }

    private static int[] bounds(Map<String, Object> member) {
        return member.get("bounds") instanceof List<?> l
                ? l.stream().mapToInt(n -> ((java.math.BigDecimal) n).intValueExact()).toArray() : new int[0];
    }

    private static void members(SymbolMemory.Members to, List<Map<String, Object>> members) {
        for (Map<String, Object> m : members) {
            String name = Json.text(m, "name");
            String type = Json.text(m, "type");
            int[] bounds = bounds(m);
            int length = Json.number(m, "length", 0);
            if (type.equals("STRUCT")) {
                if (bounds.length > 2) {
                    throw new IllegalArgumentException("an array of structures has one dimension in a fixture");
                }
                List<Map<String, Object>> inner = Json.objects(m, "members");
                if (bounds.length > 0) {
                    to.structures(name, s -> members(s, inner), bounds);
                } else {
                    to.structure(name, s -> members(s, inner));
                }
            } else if (bounds.length > 0) {
                S7Type t = S7Type.parse(type);
                if (length > 0) {
                    to.texts(name, t, length, bounds);
                } else {
                    to.array(name, t, bounds);
                }
            } else if (length > 0) {
                to.text(name, S7Type.parse(type), length);
            } else {
                to.variable(name, S7Type.parse(type));
            }
        }
    }

    /** The values by name. */
    private static void values(String prefix, List<Map<String, Object>> members, Map<String, Object> to) {
        for (Map<String, Object> m : members) {
            String name = prefix + Json.text(m, "name");
            int[] bounds = bounds(m);
            if (m.get("type").equals("STRUCT")) {
                List<Map<String, Object>> inner = Json.objects(m, "members");
                if (bounds.length == 0) {
                    values(name + ".", inner, to);
                    continue;
                }
                // In an array of structures a member has a list "values", one for each structure.
                for (int i = bounds[0]; i <= bounds[1]; i++) {
                    List<Map<String, Object>> one = new ArrayList<>();
                    for (Map<String, Object> member : inner) {
                        Map<String, Object> copy = new LinkedHashMap<>(member);
                        copy.put("value", ((List<?>) member.get("values")).get(i - bounds[0]));
                        one.add(copy);
                    }
                    values(name + "[" + i + "].", one, to);
                }
                continue;
            }
            Object v = m.get("value");
            if (v != null) {
                to.put(name, Values.of(S7Type.parse(Json.text(m, "type")), v));
            }
        }
    }

    // --- state ---

    private static void quietly(Path path, Map<String, Object> about, String status, Ready ready) {
        try {
            snapshot(path, about, status, ready);
        } catch (IOException | RuntimeException e) {
            return; // Diagnostics must not end the server.
        }
    }

    private static void snapshot(Path path, Map<String, Object> about, String status, Ready ready) throws IOException {
        Map<String, Object> fixture = new LinkedHashMap<>();
        for (String key : List.of("id", "revision", "compiledSha256")) {
            if (about.get(key) != null) {
                fixture.put(key, about.get(key));
            }
        }
        Map<String, Object> doc = new LinkedHashMap<>();
        doc.put("fixture", fixture);
        doc.put("implementation", About.implementation());
        doc.put("serverStatus", status);
        doc.put("lastUpdateTime", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString());
        doc.put("areas", ready.areas().get());
        Files.createDirectories(path.toAbsolutePath().getParent());
        Path tmp = path.resolveSibling(path.getFileName() + ".tmp");
        Files.writeString(tmp, Json.write(doc) + "\n");
        Files.move(tmp, path, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }
}
