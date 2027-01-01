// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2027 OT Fabric. Part of the java adapter of s7comm-interop; see ../../../../LICENSE.
package io.otfabric.s7interop;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** JSON, as far as fixtures and result documents need it: the JDK has none. */
final class Json {

    private final String text;
    private int at;

    private Json(String text) {
        this.text = text;
    }

    /** Objects are maps, arrays lists, numbers BigDecimal. */
    static Object parse(String text) {
        Json j = new Json(text);
        Object value = j.value(0);
        j.blank();
        if (j.at != text.length()) {
            throw j.wrong();
        }
        return value;
    }

    private IllegalArgumentException wrong() {
        return new IllegalArgumentException("not JSON at character " + at);
    }

    private void blank() {
        while (at < text.length() && " \t\r\n".indexOf(text.charAt(at)) >= 0) {
            at++;
        }
    }

    private char next() {
        if (at >= text.length()) {
            throw wrong();
        }
        return text.charAt(at++);
    }

    private boolean take(char c) {
        blank();
        if (at < text.length() && text.charAt(at) == c) {
            at++;
            return true;
        }
        return false;
    }

    private void need(char c) {
        if (!take(c)) {
            throw wrong();
        }
    }

    private Object value(int depth) {
        if (depth > 64) {
            throw wrong();
        }
        if (take('{')) {
            Map<String, Object> map = new LinkedHashMap<>();
            if (take('}')) {
                return map;
            }
            do {
                need('"');
                String key = string();
                need(':');
                map.put(key, value(depth + 1));
            } while (take(','));
            need('}');
            return map;
        }
        if (take('[')) {
            List<Object> list = new ArrayList<>();
            if (take(']')) {
                return list;
            }
            do {
                list.add(value(depth + 1));
            } while (take(','));
            need(']');
            return list;
        }
        if (take('"')) {
            return string();
        }
        int start = at;
        while (at < text.length() && "+-.0123456789abcdefghijklmnopqrstuvwxyzE".indexOf(text.charAt(at)) >= 0) {
            at++;
        }
        String word = text.substring(start, at);
        return switch (word) {
            case "true" -> true;
            case "false" -> false;
            case "null" -> null;
            default -> {
                if (!word.matches("-?(0|[1-9][0-9]*)(\\.[0-9]+)?([eE][+-]?[0-9]+)?")) {
                    throw wrong();
                }
                yield new BigDecimal(word);
            }
        };
    }

    private String string() {
        StringBuilder sb = new StringBuilder();
        for (char c = next(); c != '"'; c = next()) {
            if (c != '\\') {
                sb.append(c);
                continue;
            }
            char e = next();
            int known = "\"\\/bfnrt".indexOf(e);
            if (known >= 0) {
                sb.append("\"\\/\b\f\n\r\t".charAt(known));
            } else if (e == 'u' && at + 4 <= text.length() && text.substring(at, at + 4).matches("[0-9a-fA-F]{4}")) {
                sb.append((char) Integer.parseInt(text.substring(at, at + 4), 16));
                at += 4;
            } else {
                throw wrong();
            }
        }
        return sb.toString();
    }

    static String write(Object value) {
        StringBuilder sb = new StringBuilder();
        write(sb, value);
        return sb.toString();
    }

    private static void write(StringBuilder sb, Object value) {
        switch (value) {
            case null -> sb.append("null");
            case Map<?, ?> map -> {
                sb.append('{');
                map.forEach((k, v) -> {
                    write(sb.length() > 0 && sb.charAt(sb.length() - 1) == '{' ? sb : sb.append(','), k.toString());
                    write(sb.append(':'), v);
                });
                sb.append('}');
            }
            case Iterable<?> list -> {
                sb.append('[');
                String separator = "";
                for (Object v : list) {
                    write(sb.append(separator), v);
                    separator = ",";
                }
                sb.append(']');
            }
            case CharSequence s -> {
                sb.append('"');
                s.chars().forEach(c -> {
                    if (c == '"' || c == '\\') {
                        sb.append('\\').append((char) c);
                    } else if (c < 0x20 || c > 0x7E) {
                        sb.append(String.format("\\u%04x", c));
                    } else {
                        sb.append((char) c);
                    }
                });
                sb.append('"');
            }
            case BigDecimal number -> sb.append(number.toPlainString());
            case Number number -> sb.append(number);
            case Boolean b -> sb.append(b);
            default -> throw new IllegalArgumentException("no JSON for " + value.getClass());
        }
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> object(Object value) {
        if (!(value instanceof Map<?, ?> map)) {
            throw new IllegalArgumentException("a JSON object is missing");
        }
        return (Map<String, Object>) map;
    }

    /** The objects of the list with this name; none when it is absent. */
    static List<Map<String, Object>> objects(Map<String, Object> in, String key) {
        return in.get(key) instanceof List<?> list ? list.stream().map(Json::object).toList() : List.of();
    }

    static String text(Map<String, Object> in, String key) {
        if (!(in.get(key) instanceof String s)) {
            throw new IllegalArgumentException("the text " + key + " is missing");
        }
        return s;
    }

    static int number(Map<String, Object> in, String key, int absent) {
        return in.get(key) == null ? absent : ((BigDecimal) in.get(key)).intValueExact();
    }
}
