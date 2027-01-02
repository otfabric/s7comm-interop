#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Container-contract smoke test of an adapter of the S7comm-plus suite.
#
# Usage: plus-smoke.sh <adapter>          e.g. plus-smoke.sh java
#
# Checks the parts of docs/CONTAINER_CONTRACT.md that need no other image: the
# commands and their exit codes; a missing fixture is refused before readiness;
# with the fixture session the server logs server_ready with the SHA-256 of its
# certificate, gets healthy, serves its own client, and stops cleanly on SIGTERM.
#
# Environment: VERSION, ADAPTER_IMAGE_<adapter>, BUILD_PLATFORM.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
export FIXTURES=fixtures/s7commplus FIXTURE_SUFFIX=.json CLIENT_TMP=1
# shellcheck source=scripts/lib.sh
source scripts/lib.sh

adapter="${1:?usage: plus-smoke.sh <adapter>}"
image="$(image_of "${adapter}")"
work="$(mktemp -d)"
trap 'cleanup; rm -rf "${work:?}"' EXIT
log "${adapter}: ${image}"

command_of() { # <args...>: a command of the image, without any capability
  "${DOCKER}" run --rm --platform="${BUILD_PLATFORM}" --read-only --tmpfs /tmp --cap-drop ALL \
    --security-opt no-new-privileges -v "${ROOT}/${FIXTURES}:/fixtures:ro" "${image}" "$@"
}
expect() { # <want> <what> <args...>
  local want="$1" what="$2" code=0
  shift 2
  command_of "$@" >/dev/null 2>&1 || code=$?
  [[ "${code}" == "${want}" ]] || { log "FAIL: ${what} exits ${code}, want ${want}"; exit 1; }
}

command_of print-capabilities | python3 scripts/check-document.py capabilities "${adapter}" >&2
grep -q '"patches": *\[\]' <<<"$(command_of version)" || { log "FAIL: version does not say which patches there are"; exit 1; }
pin="$(printf '0%.0s' {1..64})"
expect 2 "an unknown command" no-such-command
expect 2 "an unknown client operation" client no-such-operation
expect 2 "a client without a pin" client plus-run-fixture --host 127.0.0.1 --fixture /fixtures/session.json
expect 6 "a client without a server" client plus-run-fixture --host 127.0.0.1 --fixture /fixtures/session.json --pin "${pin}"
expect 2 "a client with a fixture that writes, for another host" \
  client plus-run-fixture --host controller.invalid --fixture /fixtures/write-refused.json --pin "${pin}"
log "ok: print-capabilities, version and the client's exit codes"
log "ok: no writes to another host"

cid=$(start_server "${adapter}" "" does-not-exist)
code=$("${DOCKER}" wait "${cid}" 2>/dev/null || echo "?")
[[ "${code}" != "0" ]] || { log "FAIL: ${adapter} started with a missing fixture"; exit 1; }
log "ok: missing fixture refused (exit ${code})"

cid=$(start_server "${adapter}" "" session --sysctl net.ipv4.ip_unprivileged_port_start=1024)
wait_ready "${cid}" || { "${DOCKER}" logs "${cid}" >&2; exit 1; }
pin="$("${DOCKER}" logs "${cid}" 2>/dev/null | sed -n 's/.*"certificate_sha256": *"\([0-9a-f]\{64\}\)".*/\1/p' | head -1)"
[[ -n "${pin}" ]] || { log "FAIL: server_ready has no certificate_sha256"; exit 1; }
[[ "$("${DOCKER}" exec "${cid}" id -u)" == "10001" ]] || { log "FAIL: the server does not run as uid 10001"; exit 1; }
log "ok: server_ready logged with the certificate, as uid 10001 on port 102"
health=""
for _ in $(seq 1 "${READY_TIMEOUT}"); do
  health="$("${DOCKER}" inspect --format '{{.State.Health.Status}}' "${cid}")"
  [[ "${health}" != "healthy" ]] || break
  sleep 1
done
[[ "${health}" == "healthy" ]] || { log "FAIL: the health check says ${health}"; exit 1; }
log "ok: healthy"
run_client "${adapter}" "${cid}" "${work}/session.json" plus-run-fixture --fixture /fixtures/session.json --pin "${pin}" \
  || { cat "${work}/session.json" "${work}/session.log" >&2; log "FAIL: the image's own client"; exit 1; }
python3 scripts/check-document.py plus-client-result "${adapter}" <"${work}/session.json" >&2
log "ok: a session of the image's own client"

"${DOCKER}" kill --signal TERM "${cid}" >/dev/null
code=$("${DOCKER}" wait "${cid}" 2>/dev/null || echo "?")
[[ "${code}" == "0" ]] || { log "FAIL: ${adapter} exit ${code} on SIGTERM, want 0"; exit 1; }
log "ok: clean stop on SIGTERM"
echo "smoke-${adapter} passed"
