"""Without arguments a server, else one of the commands of docs/CONTAINER_CONTRACT.md."""

from __future__ import annotations

import json
import sys

from s7plus_interop import about, client, server


def main() -> None:
    args = sys.argv[1:]
    if not args:
        raise SystemExit(server.run())
    try:
        if args == ["version"]:
            print(json.dumps(about.version()))
        elif args == ["print-capabilities"]:
            print(json.dumps(about.capabilities()))
        elif args[0] == "client":
            raise SystemExit(client.run(args[1:]))
        else:
            raise client.UsageError(f"unknown command {args[0]}")
    except client.UsageError as error:
        print(f"usage: {error}", file=sys.stderr)
        raise SystemExit(client.USAGE) from error


if __name__ == "__main__":
    main()
