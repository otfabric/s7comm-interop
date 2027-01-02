// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2027 OT Fabric. Part of the java adapter of s7comm-interop; see ../../../../LICENSE.
package io.otfabric.s7interop;

import com.monindo.protocol.s7comm.BlockEntry;
import com.monindo.protocol.s7comm.BlockInfo;
import com.monindo.protocol.s7comm.BlockType;
import com.monindo.protocol.s7comm.ConnectionClosedException;
import com.monindo.protocol.s7comm.ConnectionRefusedException;
import com.monindo.protocol.s7comm.CpuIdentity;
import com.monindo.protocol.s7comm.Protection;
import com.monindo.protocol.s7comm.S7Address;
import com.monindo.protocol.s7comm.S7Area;
import com.monindo.protocol.s7comm.S7CertificateException;
import com.monindo.protocol.s7comm.S7Data;
import com.monindo.protocol.s7comm.S7ErrorException;
import com.monindo.protocol.s7comm.S7Exception;
import com.monindo.protocol.s7comm.S7ItemException;
import com.monindo.protocol.s7comm.S7PlusErrorException;
import com.monindo.protocol.s7comm.S7SymbolException;
import com.monindo.protocol.s7comm.S7TimeoutException;
import com.monindo.protocol.s7comm.S7Type;
import com.monindo.protocol.s7comm.S7Value;
import com.monindo.protocol.s7comm.SystemStatusList;
import com.monindo.protocol.s7comm.client.ClientLimits;
import com.monindo.protocol.s7comm.client.ConnectionInfo;
import com.monindo.protocol.s7comm.client.ReadResult;
import com.monindo.protocol.s7comm.client.S7Client;
import com.monindo.protocol.s7comm.client.WriteRequest;
import com.monindo.protocol.s7comm.client.WriteResult;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/**
 * The client role: the library's own client. It reports what it saw as one JSON document and judges nothing. What the
 * library has no way to do is {@code client-unsupported}, and never worked around.
 */
final class Client {

    static final List<String> OPERATIONS = List.of("run-fixture", "identity", "state", "protection", "blocks", "block-list",
            "block-info", "szl", "plus-run-fixture");
    private static final Set<String> OPTIONS = Set.of("host", "port", "rack", "slot", "pdu", "timeout-ms", "fixture", "type",
            "number", "id", "index", "pin");

    /** Where the client connects to. */
    record Target(String host, int port, int rack, int slot, int pdu, Duration timeout) {
    }

    /** The library has no way to do this. */
    static final class Unsupported extends RuntimeException {
        private static final long serialVersionUID = 1L;

        Unsupported(String message) {
            super(message);
        }
    }

    /** The value was refused before anything was sent. */
    static final class NotSent extends RuntimeException {
        private static final long serialVersionUID = 1L;

        NotSent(String message) {
            super(message);
        }
    }

    /** A piece of work whose failure becomes an outcome. */
    interface Step {
        void run() throws Exception;
    }

    private Client() {
    }

    static int run(List<String> args) {
        if (args.isEmpty() || !OPERATIONS.contains(args.get(0))) {
            throw new Main.UsageException("client needs an operation: " + String.join(", ", OPERATIONS));
        }
        String operation = args.get(0);
        Map<String, String> o = new LinkedHashMap<>();
        for (int i = 1; i < args.size(); i += 2) {
            String key = args.get(i);
            if (!key.startsWith("--") || !OPTIONS.contains(key.substring(2)) || i + 1 >= args.size()) {
                throw new Main.UsageException("unknown or incomplete option " + key);
            }
            o.put(key.substring(2), args.get(i + 1));
        }
        if (!o.containsKey("host")) {
            throw new Main.UsageException("--host is required");
        }
        if (operation.endsWith("run-fixture") && !o.containsKey("fixture")) {
            throw new Main.UsageException("--fixture is required");
        }
        Target target = new Target(o.get("host"), number(o, "port", "102", 1, 65535), number(o, "rack", "0", 0, 7),
                number(o, "slot", "2", 0, 31), number(o, "pdu", "480", 240, 960),
                Duration.ofMillis(number(o, "timeout-ms", "5000", 1, 600_000)));
        if (operation.equals("plus-run-fixture")) {
            return PlusClient.run(target, o);
        }
        Map<String, Object> doc = new LinkedHashMap<>();
        doc.put("schemaVersion", "1.0");
        doc.put("document", "client-result");
        doc.put("implementation", About.implementation());
        doc.put("operation", operation);
        int code;
        if (operation.equals("run-fixture")) {
            code = runFixture(target, fixture(o.get("fixture"), "snap-interop-compiled-fixture"), doc);
        } else {
            doc.put("target", target(target));
            code = note(doc, () -> {
                try (S7Client client = connect(target, target.pdu())) {
                    doc.put("result", engineering(client, operation, o));
                }
            });
            refusal(doc);
        }
        System.out.println(Json.write(doc));
        return code;
    }

    static Map<String, Object> fixture(String path, String format) {
        try {
            Map<String, Object> f = Json.object(Json.parse(Files.readString(Path.of(path))));
            if (!format.equals(f.get("format"))) {
                throw new IllegalArgumentException("its format is not " + format);
            }
            return f;
        } catch (IOException | IllegalArgumentException e) {
            throw new Main.UsageException("cannot read fixture " + path + ": " + e.getMessage());
        }
    }

    static int number(Map<String, String> options, String key, String absent, int low, int high) {
        String text = options.getOrDefault(key, absent);
        try {
            int v = Integer.decode(text);
            if (v >= low && v <= high) {
                return v;
            }
        } catch (NumberFormatException | NullPointerException e) {
            throw new Main.UsageException("--" + key + " is not a number");
        }
        throw new Main.UsageException("--" + key + " is out of range");
    }

    private static Map<String, Object> target(Target t) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("host", t.host());
        m.put("port", t.port());
        m.put("rack", t.rack());
        m.put("slot", t.slot());
        return m;
    }

    /** Runs a step, and puts its outcome and its error into doc. Gives the exit code. */
    static int note(Map<String, Object> doc, Step step) {
        try {
            step.run();
            doc.put("outcome", "success");
            return Main.OK;
        } catch (Unsupported e) {
            return failed(doc, "client-unsupported", e, null, Main.UNSUPPORTED);
        } catch (NotSent e) {
            return failed(doc, "not-sent", e, null, Main.PROTOCOL);
        } catch (S7ItemException e) {
            return failed(doc, item(e.returnCode().code()), e, e.returnCode().code(), Main.PROTOCOL);
        } catch (S7ErrorException e) {
            return failed(doc, e.error() == 0x8104 ? "unsupported" : "protocol-failure", e, e.error(), Main.PROTOCOL);
        } catch (S7PlusErrorException e) {
            doc.put("returnValue", String.format("0x%016X", e.returnValue()));
            return failed(doc, "refused", e, null, Main.PROTOCOL);
        } catch (S7SymbolException e) {
            boolean unknown = e.reason() == S7SymbolException.Reason.NOT_FOUND;
            return failed(doc, unknown ? "name-unknown" : "protocol-failure", e, null, Main.PROTOCOL);
        } catch (S7CertificateException e) {
            return failed(doc, "certificate-refused", e, null, Main.CONNECTION);
        } catch (S7TimeoutException e) {
            return failed(doc, "timeout", e, null, Main.TIMEOUT);
        } catch (ConnectionClosedException | ConnectionRefusedException e) {
            return failed(doc, "transport-failure", e, null, Main.CONNECTION);
        } catch (S7Exception e) {
            return failed(doc, "protocol-failure", e, null, Main.PROTOCOL);
        } catch (Exception e) {
            return failed(doc, "client-failure", e, null, Main.FAIL);
        }
    }

    private static int failed(Map<String, Object> doc, String outcome, Exception e, Integer code, int exit) {
        doc.put("outcome", outcome);
        doc.put("error", String.valueOf(e.getMessage() == null ? e : e.getMessage()));
        if (code != null) {
            doc.put("nativeError", String.format("0x%02X", code));
        }
        return exit;
    }

    private static String item(int code) {
        return switch (code) {
            case 0x05, 0x0A -> "address-out-of-range";
            case 0x03 -> "write-protected";
            default -> "protocol-failure";
        };
    }

    /** An engineering operation that the PLC refused is refused, whatever the code; nativeError has it. */
    private static void refusal(Map<String, Object> doc) {
        if (doc.containsKey("nativeError")) {
            doc.put("outcome", "refused");
        }
    }

    private static S7Client connect(Target t, int pdu) {
        ClientLimits d = ClientLimits.defaults();
        S7Client client = S7Client.builder(t.host()).port(t.port()).rackSlot(t.rack(), t.slot()).retryReads(false)
                .limits(new ClientLimits(d.parallelJobs(), d.queuedJobs(), t.timeout(), t.timeout(), pdu, d.answerOctets()))
                .build();
        try {
            S7Client.await(client.connect());
            return client;
        } catch (RuntimeException e) {
            client.close();
            throw e;
        }
    }

    // --- the steps of a fixture ---

    private static int runFixture(Target given, Map<String, Object> fixture, Map<String, Object> doc) {
        Map<String, Object> server = Json.object(fixture.get("server"));
        Target t = new Target(given.host(), given.port(), Json.number(server, "rack", given.rack()),
                Json.number(server, "slot", given.slot()), given.pdu(), given.timeout());
        doc.put("target", target(t));
        List<Object> steps = new ArrayList<>();
        int code = note(doc, () -> {
            S7Client[] client = {connect(t, t.pdu())};
            try {
                doc.put("pduSize", S7Client.await(client[0].connect()).pduLength());
                int index = 0;
                for (Map<String, Object> e : Json.objects(fixture, "expectations")) {
                    Map<String, Object> step = new LinkedHashMap<>();
                    step.put("index", index++);
                    step.put("operation", e.get("operation"));
                    steps.add(step);
                    if ("concurrent-read".equals(e.get("operation"))) {
                        concurrent(t, e, step);
                    } else {
                        note(step, () -> step(t, client, e, step));
                    }
                }
            } finally {
                client[0].close();
            }
        });
        if (code == Main.OK) {
            doc.put("result", Map.of("fixture", Json.text(Json.object(fixture.get("fixture")), "id"), "steps", steps));
        }
        return code;
    }

    private static void step(Target t, S7Client[] client, Map<String, Object> e, Map<String, Object> step) {
        switch (Json.text(e, "operation")) {
            case "read", "final-state", "rejected-read" -> step.put("bytesHex", read(client[0], e));
            case "write", "rejected-write" -> S7Client.await(client[0].write(address(e), value(e)));
            case "multi-read" -> multiRead(client[0], e, step);
            case "multi-write" -> multiWrite(client[0], e, step);
            case "list-blocks" -> step.put("blockCounts", counts(client[0]));
            case "negotiate" -> {
                try (S7Client own = connect(t, Json.number(e, "pduSize", 0))) {
                    step.put("pduSize", S7Client.await(own.connect()).pduLength());
                }
            }
            case "reconnect" -> {
                client[0].close();
                client[0] = connect(t, t.pdu());
            }
            default -> throw new Unsupported("unknown fixture operation");
        }
    }

    /** The address of a step or of an item: one bit, or octets. */
    private static S7Address address(Map<String, Object> e) {
        Map<String, Object> a = Json.object(e.get("area"));
        S7Area area = Server.area(a);
        int db = Json.number(a, "number", 0);
        int start = Json.number(e, "offset", 0);
        if (e.containsKey("bit")) {
            return S7Address.builder(area).dataBlock(db).offset(start).bit(Json.number(e, "bit", 0)).type(S7Type.BOOL).build();
        }
        if (!"byte".equals(e.getOrDefault("wordLen", "byte"))) {
            throw new Unsupported("the library asks for octets of every type, and never with the word length " + e.get("wordLen"));
        }
        return S7Address.octets(area, db, start, length(e));
    }

    private static int length(Map<String, Object> e) {
        int length = Json.number(e, "length", 0);
        if (length > 0) {
            return length;
        }
        // A write has its data. A read without a length asks for as many octets as it expects.
        Map<String, Object> hex = Json.object(e.get(e.containsKey("data") ? "data" : "result"));
        return Json.text(hex, "hex").length() / 2;
    }

    private static S7Value value(Map<String, Object> e) {
        byte[] octets = HexFormat.of().parseHex(Json.text(Json.object(e.get("data")), "hex"));
        return e.containsKey("bit") ? S7Value.bool(octets.length > 0 && octets[0] != 0) : S7Value.bytes(S7Data.of(octets));
    }

    private static String hex(S7Value v) {
        return v.type() == S7Type.BOOL ? (v.asBoolean() ? "01" : "00") : HexFormat.of().formatHex(v.asData().bytes());
    }

    private static String read(S7Client client, Map<String, Object> e) {
        return hex(S7Client.await(client.read(address(e))));
    }

    private static void multiRead(S7Client client, Map<String, Object> e, Map<String, Object> step) {
        List<S7Address> addresses = Json.objects(e, "items").stream().map(Client::address).toList();
        List<Object> items = new ArrayList<>();
        int message = 0;
        for (ReadResult r : S7Client.await(client.readAll(addresses))) {
            OptionalInt number = r.message();
            if (number.isPresent()) {
                if (message != 0 && number.getAsInt() != message) {
                    throw new Unsupported("the library put the items into several jobs");
                }
                message = number.getAsInt();
            }
            Map<String, Object> item = new LinkedHashMap<>();
            note(item, () -> {
                if (r.failure().isPresent()) {
                    throw r.failure().get();
                }
                item.put("bytesHex", hex(r.value()));
            });
            items.add(item);
        }
        step.put("items", items);
    }

    /** The library packs the items into as few jobs as it can. It does not tell how many it sent. */
    private static void multiWrite(S7Client client, Map<String, Object> e, Map<String, Object> step) {
        List<WriteRequest> requests = Json.objects(e, "items").stream().map(i -> new WriteRequest(address(i), value(i))).toList();
        List<Object> items = new ArrayList<>();
        for (WriteResult r : S7Client.await(client.writeAll(requests))) {
            Map<String, Object> item = new LinkedHashMap<>();
            Optional<S7Exception> failure = r.failure();
            note(item, () -> {
                if (failure.isPresent()) {
                    throw failure.get();
                }
            });
            items.add(item);
        }
        step.put("items", items);
    }

    private static void concurrent(Target t, Map<String, Object> e, Map<String, Object> step) {
        int count = Math.max(Json.number(e, "clients", 2), 2);
        List<Future<Map<String, Object>>> running = new ArrayList<>();
        try (ExecutorService pool = Executors.newFixedThreadPool(count)) {
            for (int i = 0; i < count; i++) {
                running.add(pool.submit(() -> {
                    Map<String, Object> seen = new LinkedHashMap<>();
                    note(seen, () -> {
                        try (S7Client own = connect(t, t.pdu())) {
                            seen.put("bytesHex", read(own, e));
                        }
                    });
                    return seen;
                }));
            }
        }
        List<Object> clients = new ArrayList<>();
        Object outcome = "success";
        for (Future<Map<String, Object>> f : running) {
            clients.add(f.resultNow());
            Object seen = f.resultNow().get("outcome");
            outcome = outcome.equals("success") ? seen : outcome;
        }
        step.put("clients", clients);
        step.put("outcome", outcome);
    }

    // --- engineering operations ---

    private static Map<String, Object> counts(S7Client client) {
        Map<BlockType, Integer> counts = S7Client.await(client.countBlocks());
        Map<String, Object> m = new LinkedHashMap<>();
        for (BlockType type : BlockType.values()) {
            // The library leaves out a type that the PLC leaves out.
            m.put(type.name(), counts.getOrDefault(type, 0));
        }
        return m;
    }

    private static BlockType type(Map<String, String> o) {
        try {
            return BlockType.valueOf(o.getOrDefault("type", ""));
        } catch (IllegalArgumentException e) {
            throw new Main.UsageException("--type is not a block type");
        }
    }

    private static Map<String, Object> engineering(S7Client client, String operation, Map<String, String> o) {
        Map<String, Object> m = new LinkedHashMap<>();
        switch (operation) {
            case "identity" -> {
                CpuIdentity i = S7Client.await(client.identity());
                m.put("orderCode", i.orderNumber());
                m.put("version", i.firmware());
                m.put("moduleTypeName", i.moduleType());
                m.put("serialNumber", i.serialNumber());
                m.put("systemName", i.stationName());
                m.put("copyright", i.copyright());
                m.put("moduleName", i.moduleName());
            }
            case "state" -> m.put("state", switch (S7Client.await(client.cpuState())) {
                case RUN -> "run";
                case STOP -> "stop";
                default -> "unknown";
            });
            case "protection" -> {
                Protection p = S7Client.await(client.protection());
                m.put("levelSelector", p.selectorLevel());
                m.put("levelParameter", p.parameterizedLevel());
                m.put("levelValid", p.validLevel());
                m.put("modeSelector", p.modeSelector());
                m.put("startupSwitch", p.startupSwitch());
            }
            case "blocks" -> m.put("counts", counts(client));
            case "block-list" -> {
                BlockType type = type(o);
                m.put("type", type.name());
                m.put("numbers", S7Client.await(client.listBlocks(type)).stream().map(BlockEntry::number).sorted().toList());
            }
            case "block-info" -> {
                // The library does not give the length of the SBB, so it is not in the document.
                BlockInfo b = S7Client.await(client.blockInfo(type(o), number(o, "number", null, 0, 0xFFFF)));
                String[] version = b.version().split("\\.");
                m.put("type", b.block().type().name());
                m.put("number", b.block().number());
                m.put("language", b.block().language());
                m.put("flags", b.block().flags());
                m.put("mc7Size", b.workMemory());
                m.put("loadSize", b.loadMemory());
                m.put("localData", b.localData());
                m.put("checksum", b.checksum());
                m.put("version", Integer.parseInt(version[0]) << 4 | Integer.parseInt(version[1]));
                m.put("codeDate", String.format("%tY/%<tm/%<td", b.codeChanged()));
                m.put("interfaceDate", String.format("%tY/%<tm/%<td", b.interfaceChanged()));
                m.put("author", b.author());
                m.put("family", b.family());
                m.put("header", b.name());
            }
            case "szl" -> {
                SystemStatusList l = S7Client.await(client.readStatusList(number(o, "id", null, 0, 0xFFFF),
                        number(o, "index", "0", 0, 0xFFFF)));
                StringBuilder hex = new StringBuilder();
                l.records().forEach(r -> hex.append(HexFormat.of().formatHex(r.bytes())));
                m.put("id", l.id());
                m.put("index", l.index());
                m.put("recordLength", l.records().isEmpty() ? 0 : l.records().get(0).length());
                m.put("recordCount", l.records().size());
                m.put("dataHex", hex.toString());
            }
            default -> throw new Main.UsageException("unknown operation " + operation);
        }
        return m;
    }
}
