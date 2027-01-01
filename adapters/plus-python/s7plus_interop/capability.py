"""The one capability the server uses: binding a port below 1024 without root."""

from __future__ import annotations

import ctypes
import sys

_VERSION_3 = 0x20080522  # _LINUX_CAPABILITY_VERSION_3
_NET_BIND_SERVICE = 1 << 10


def raise_bind_capability() -> None:
    """Make CAP_NET_BIND_SERVICE effective when the process is permitted it.

    The interpreter's file capability is permitted, not effective, so that a
    client runs without it: the kernel refuses to start a program whose effective
    capability the container does not have. Without it the port may still be
    allowed; the bind reports it if not. Call it before any thread starts.
    """
    if sys.platform != "linux":
        return
    libc = ctypes.CDLL(None)
    header = (ctypes.c_uint32 * 2)(_VERSION_3, 0)
    # Two sets of effective, permitted and inheritable; the bit is in the first.
    data = (ctypes.c_uint32 * 6)()
    if libc.capget(header, data) != 0:
        return
    data[0] |= data[1] & _NET_BIND_SERVICE
    libc.capset(header, data)
