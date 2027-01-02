// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2027 OT Fabric. Part of the java adapter of s7comm-interop; see ../../../../LICENSE.
package io.otfabric.s7interop;

import com.monindo.protocol.s7comm.S7Type;
import java.util.List;
import java.util.Map;

/** The tests of the adapter that need no server. The image build runs them, and fails when one fails. */
public final class SelfTest {

    private static int failures;

    private SelfTest() {
    }

    private static void same(String what, Object want, Object got) {
        if (!want.equals(got)) {
            failures++;
            System.err.println("FAIL " + what + ": " + got + ", want " + want);
        }
    }

    private static void refused(String what, Class<? extends Exception> want, Runnable r) {
        try {
            r.run();
            same(what, want.getSimpleName(), "no exception");
        } catch (RuntimeException e) {
            same(what, want, e.getClass());
        }
    }

    public static void main(String[] args) {
        String text = "{\"a\":[1,-2.5,true,null,\"\\u00e4\\\"\\\\\\n\"],\"b\":{}}";
        Map<String, Object> doc = Json.object(Json.parse(text));
        same("JSON goes round", doc, Json.parse(Json.write(doc)));
        same("JSON keeps a text", "\u00e4\"\\\n", ((List<?>) doc.get("a")).get(4));
        for (String bad : List.of("", "{", "[1,]", "{\"a\" 1}", "01x", "\"", "{} {}", "tru")) {
            refused("JSON " + bad, IllegalArgumentException.class, () -> Json.parse(bad));
        }

        Map<S7Type, String> values = Map.ofEntries(Map.entry(S7Type.BOOL, "true"), Map.entry(S7Type.BYTE, "165"),
                Map.entry(S7Type.CHAR, "\"C\""), Map.entry(S7Type.WORD, "48879"), Map.entry(S7Type.INT, "-1234"),
                Map.entry(S7Type.DWORD, "3735928559"), Map.entry(S7Type.DINT, "-123456789"), Map.entry(S7Type.REAL, "3.5"),
                Map.entry(S7Type.LREAL, "-2.25"), Map.entry(S7Type.USINT, "200"), Map.entry(S7Type.UINT, "60000"),
                Map.entry(S7Type.UDINT, "4000000000"), Map.entry(S7Type.SINT, "-5"),
                Map.entry(S7Type.ULINT, "\"18446744073709551615\""), Map.entry(S7Type.LINT, "\"-9223372036854775808\""),
                Map.entry(S7Type.LWORD, "\"1311768467463790320\""), Map.entry(S7Type.STRING, "\"hello\""),
                Map.entry(S7Type.WSTRING, "\"w\u00e4h\""), Map.entry(S7Type.TIME, "-1500"),
                Map.entry(S7Type.LTIME, "\"-1500000001\""));
        for (String text64 : List.of("\"NaN\"", "\"Infinity\"", "\"-Infinity\"")) {
            for (S7Type type : List.of(S7Type.REAL, S7Type.LREAL)) {
                same("value of " + type, text64, Json.write(Values.json(Values.of(type, Json.parse(text64)), false)));
            }
        }
        values.forEach((type, json) -> same("value of " + type, Json.parse(json),
                Json.parse(Json.write(Values.json(Values.of(type, Json.parse(json)), false)))));
        same("an array", "[1,-2]", Json.write(Values.json(Values.of(S7Type.INT, Json.parse("[1,-2]")), true)));

        for (List<String> bad : List.of(List.<String>of(), List.of("nope"), List.of("state"), List.of("state", "--host"),
                List.of("state", "--nope", "1"), List.of("state", "--host", "h", "--port", "0"),
                List.of("state", "--host", "h", "--port", "x"), List.of("run-fixture", "--host", "h"),
                List.of("run-fixture", "--host", "h", "--fixture", "/does/not/exist"),
                List.of("plus-run-fixture", "--host", "h", "--fixture", "f", "--pin", "ABC"))) {
            refused("client " + bad, Main.UsageException.class, () -> Client.run(bad));
        }
        for (Map.Entry<String, Boolean> host : Map.of("127.0.0.1", true, "localhost", true, "host.docker.internal", true, "::1", true,
                "192.168.0.1", false, "127.0.0.1.example.com", false, "plc", false, "0.0.0.0", false).entrySet()) {
            same("on this machine: " + host.getKey(), host.getValue(), PlusClient.onThisMachine(host.getKey()));
        }
        if (failures > 0) {
            System.exit(1);
        }
        System.out.println("the tests of the adapter passed");
    }
}
