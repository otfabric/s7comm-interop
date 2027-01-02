// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2027 OT Fabric. Part of the java adapter of s7comm-interop; see ../../../../LICENSE.
package io.otfabric.s7interop;

import com.monindo.protocol.s7comm.S7Type;
import com.monindo.protocol.s7comm.S7Value;
import java.math.BigDecimal;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;

/**
 * Values between the library and JSON. Integers of 64 bits are decimal texts in JSON, because many readers lose digits. A TIME is
 * its milliseconds, and an LTIME its nanoseconds as a text. NaN and the infinities, which JSON does not have, are texts too.
 */
final class Values {

    private static final Set<S7Type> LONG = Set.of(S7Type.LWORD, S7Type.LINT, S7Type.ULINT);

    private Values() {
    }

    static S7Value of(S7Type type, Object json) {
        List<?> all = json instanceof List<?> l ? l : List.of(json);
        List<Object> elements = new ArrayList<>();
        for (Object v : all) {
            elements.add(switch (v) {
                case Boolean b -> b;
                case BigDecimal n when type == S7Type.REAL -> n.floatValue();
                case BigDecimal n when type == S7Type.LREAL -> n.doubleValue();
                case BigDecimal n when type == S7Type.TIME -> Duration.ofMillis(n.longValueExact());
                case BigDecimal n -> n.longValueExact();
                // The library has the octets of a ULINT and an LWORD as a signed long.
                case String s when LONG.contains(type) -> type == S7Type.LINT ? Long.parseLong(s) : Long.parseUnsignedLong(s);
                case String s when type == S7Type.LTIME -> Duration.ofNanos(Long.parseLong(s));
                case String s when type == S7Type.REAL -> Float.parseFloat(s);
                case String s when type == S7Type.LREAL -> Double.parseDouble(s);
                case String s -> s;
                default -> throw new IllegalArgumentException("no value of " + type + ": " + v);
            });
        }
        return S7Value.of(type, elements);
    }

    /** One element, or a list for an array. */
    static Object json(S7Value value, boolean array) {
        List<Object> l = new ArrayList<>();
        for (Object e : value.elements()) {
            l.add(switch (e) {
                case Boolean b -> b;
                case Long n when value.type() == S7Type.ULINT || value.type() == S7Type.LWORD -> Long.toUnsignedString(n);
                case Number n when LONG.contains(value.type()) -> n.toString();
                case Float n when !Float.isFinite(n) -> n.toString();
                case Double n when !Double.isFinite(n) -> n.toString();
                case Number n -> n;
                case Duration d when value.type() == S7Type.TIME -> d.toMillis();
                case Duration d when value.type() == S7Type.LTIME -> Long.toString(d.toNanos());
                case Character c -> c.toString();
                default -> e.toString();
            });
        }
        return array ? l : l.get(0);
    }
}
