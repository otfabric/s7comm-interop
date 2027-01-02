// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2027 OT Fabric. Part of the java adapter of s7comm-interop; see ../../../../LICENSE.
package io.otfabric.s7interop;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** What the image says of itself, and its log. */
final class About {

    static final String ADAPTER_VERSION = "0.2.0";

    private static final List<String> SERVER = List.of("access.read-only-enforce", "area.db", "area.inputs", "area.markers",
            "area.outputs", "operation.bit", "operation.block-list", "operation.concurrent-read", "operation.multi-item",
            "operation.pdu-negotiation", "operation.read", "operation.reconnect", "operation.word-length", "operation.write",
            "plus.access-level", "plus.access-refused", "plus.areas", "plus.block-list", "plus.browse", "plus.durations",
            "plus.read", "plus.session", "plus.structures", "plus.symbol-checksum", "plus.write", "plus.write-no-answer");
    /** Without operation.word-length: the library asks for every type but a single bit as BYTE. */
    private static final List<String> CLIENT = List.of("area.db", "area.inputs", "area.markers", "area.outputs",
            "operation.bit", "operation.block-list", "operation.concurrent-read", "operation.multi-item",
            "operation.pdu-negotiation", "operation.read", "operation.reconnect", "operation.write", "plus.access-level",
            "plus.access-refused", "plus.areas", "plus.block-list", "plus.browse", "plus.durations", "plus.read",
            "plus.session", "plus.structures", "plus.write");

    private About() {
    }

    private static String property(String key) {
        return System.getProperty("s7interop." + key, "unknown");
    }

    /** The fields of the schemas; upstreamRevision is the commit of the server. */
    static Map<String, Object> implementation() {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("name", "java");
        m.put("adapterVersion", ADAPTER_VERSION);
        m.put("upstream", "s7comm-java-server, s7comm-java-client");
        m.put("upstreamVersion", property("version"));
        m.put("upstreamRevision", property("server"));
        m.put("independentEngine", true);
        return m;
    }

    static Map<String, Object> version() {
        Map<String, Object> m = implementation();
        m.put("sources", Map.of("s7comm-java-common", property("common"), "s7comm-java-client", property("client"),
                "s7comm-java-server", property("server")));
        m.put("license", "AGPL-3.0-only");
        m.put("patches", List.of());
        m.put("evidence", "A simulator and a client, no real controller. S7comm-plus: its NOTICE names HarpoS7 and "
                + "s7commplus-python as sources, so agreement with s7commplus-python is not independent proof. See /licenses.");
        return m;
    }

    static Map<String, Object> capabilities() {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("schemaVersion", "1.1");
        m.put("document", "capabilities");
        m.put("implementation", implementation());
        m.put("roles", List.of("server", "client"));
        m.put("server", SERVER);
        m.put("client", CLIENT);
        m.put("clientOperations", List.copyOf(Client.OPERATIONS));
        return m;
    }

    static void log(String level, String event, String fixture, Map<String, Object> fields) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("timestamp", java.time.Instant.now().truncatedTo(java.time.temporal.ChronoUnit.MILLIS).toString());
        m.put("level", level);
        m.put("implementation", "java");
        m.put("event", event);
        m.put("fixture_id", fixture);
        m.put("adapter_version", ADAPTER_VERSION);
        m.putAll(fields);
        System.out.println(Json.write(m));
    }
}
