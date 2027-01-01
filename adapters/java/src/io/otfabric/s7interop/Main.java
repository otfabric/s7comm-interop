// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2027 OT Fabric. Part of the java adapter of s7comm-interop; see ../../../../LICENSE.
package io.otfabric.s7interop;

import java.util.List;

/** Without arguments a server, else one of the commands of docs/CONTAINER_CONTRACT.md. */
public final class Main {

    static final int OK = 0;
    static final int FAIL = 1;
    static final int USAGE = 2;
    static final int UNSUPPORTED = 3;
    static final int TIMEOUT = 4;
    static final int PROTOCOL = 5;
    static final int CONNECTION = 6;

    private Main() {
    }

    /** The command line is wrong. */
    static final class UsageException extends RuntimeException {
        private static final long serialVersionUID = 1L;

        UsageException(String message) {
            super(message);
        }
    }

    public static void main(String[] args) throws InterruptedException {
        int code;
        if (args.length == 0) {
            code = Server.run();
        } else {
            code = command(List.of(args));
        }
        System.exit(code);
    }

    private static int command(List<String> args) {
        try {
            switch (args.get(0)) {
                case "version" -> System.out.println(Json.write(About.version()));
                case "print-capabilities" -> System.out.println(Json.write(About.capabilities()));
                case "client" -> {
                    return Client.run(args.subList(1, args.size()));
                }
                default -> throw new UsageException("unknown command " + args.get(0));
            }
            return OK;
        } catch (UsageException e) {
            System.err.println("usage: " + e.getMessage());
            return USAGE;
        }
    }
}
