# ADR 0006: The reference images are clients too

**Status:** accepted

## Context

The images were servers only, so they could test S7 clients but no S7 server.
An S7 server had only its own library's client, or a client written by the same
people, as evidence.

## Decision

- The client is a role of the existing images, not an image of its own: one pin,
  one build and one set of notices per implementation.
- A client reports observations as one JSON document. `interop-probe` compares
  them with the fixture. An adapter that judged itself could hide a difference.
- The client is the library's public client. What it has no way to do is
  `client-unsupported`; the adapter builds no PDU to fill the gap.
- Engineering operations have no expected values here, because the servers make
  their values up. The clients are compared with each other, and a server under
  test brings its own values.
- No operation changes a PLC, except the writes of a fixture.

## Consequences

The contract moves to 1.2. The server role is unchanged, including its exit
codes; the new commands use the organisation's.
