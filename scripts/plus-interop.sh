#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# The S7comm-plus suite: every client against every server, over TLS.
#
# Usage: plus-interop.sh [adapter...]        default: java plus-python
#
# Each fixture of tests/plus-cases.tsv: a fresh server, then the client's
# `plus-run-fixture` with the SHA-256 of the server's certificate, which the
# server logs. scripts/plus-results.py judges what the client saw against the
# fixture. A server is asked with every fixture that it can load; what it then
# refuses is a result, not left out. The documents land in
# PLUS_REPORT_DIR/<client>-<server>/ and PLUS_REPORT_DIR/results.json
# (interop-result-v1), which decides: a fail, an infra-error, a stale entry of
# tests/known-plus-differences.tsv, a result that is unsupported and not listed in
# tests/expected-unsupported.tsv (or listed and no longer so), or no pass fails the run.
#
# A client shares the network namespace of its server, so no port is published.
# Only the question without TLS comes from the host, on the loopback interface.
#
# Environment: VERSION, ADAPTER_IMAGE_<adapter>, SERVERS (when they are not the
# clients), BUILD_PLATFORM, PLUS_REPORT_DIR (default reports/plus), FIXTURE
# (one fixture ID).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
export FIXTURES=fixtures/s7commplus FIXTURE_SUFFIX=.json CLIENT_TMP=1
# shellcheck source=scripts/lib.sh
source scripts/lib.sh

clients=("$@")
[[ $# -gt 0 ]] || clients=(java plus-python)
read -ra servers <<<"${SERVERS:-${clients[*]}}"
OUT="${PLUS_REPORT_DIR:-reports/plus}"
trap cleanup EXIT
# A run that stops early leaves no result of an earlier one.
rm -f "${OUT:?}/results.json"

fixtures=()
while IFS=$'\t' read -r id _; do
  [[ -n "${FIXTURE:-}" && "${FIXTURE}" != "${id}" ]] || fixtures+=("${id}")
done < <(grep -vE '^[[:space:]]*(#|$)' tests/plus-cases.tsv)
[[ "${#fixtures[@]}" -gt 0 ]] || { log "no fixture ${FIXTURE:-} in tests/plus-cases.tsv"; exit 2; }
for id in "${fixtures[@]}"; do
  [[ -f "${FIXTURES}/${id}.json" ]] || { log "tests/plus-cases.tsv lists ${id}, and ${FIXTURES}/${id}.json is not there"; exit 2; }
done

pin_of() { # <container>: the SHA-256 of the certificate that the server logged
  "${DOCKER}" logs "$1" 2>/dev/null | sed -n 's/.*"certificate_sha256": *"\([0-9a-f]\{64\}\)".*/\1/p' | head -1
}

against() { # <server>: every client and fixture
  local server="$1" client cid id pin rc
  for id in "${fixtures[@]}"; do
    python3 scripts/plus-results.py serves "${OUT}/${server}.capabilities.json" "${FIXTURES}/${id}.json" || continue
    for client in "${clients[@]}"; do
      cid=$(start_server "${server}" "" "${id}")
      wait_ready "${cid}" || true
      pin="$(pin_of "${cid}")"
      rc=0
      run_client "${client}" "${cid}" "${OUT}/${client}-${server}/${id}.json" \
        plus-run-fixture --fixture "/fixtures/${id}.json" --pin "${pin:-none}" || rc=$?
      log "${client} -> ${server} ${id}: client exit ${rc}"
      "${DOCKER}" logs "${cid}" >"${OUT}/${client}-${server}/${id}.server.log" 2>&1 || true
      stop_server "${cid}"
    done
  done
  # A session that does not ask for TLS: what does the server answer?
  cid=$(start_server "${server}" any session)
  wait_ready "${cid}" || true
  python3 scripts/plus-results.py without-tls \
    "$("${DOCKER}" port "${cid}" 102/tcp | head -1)" >"${OUT}/${server}.without-tls.json" || true
  # A server that closed the connection logs why, a moment before or after.
  for _ in $(seq 1 50); do
    "${DOCKER}" logs "${cid}" >"${OUT}/${server}.without-tls.server.log" 2>&1 || true
    if ! grep -q '"closed"' "${OUT}/${server}.without-tls.json" \
      || grep -q '"security_refused"' "${OUT}/${server}.without-tls.server.log"; then break; fi
    sleep 0.1
  done
  stop_server "${cid}"
}

started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
mkdir -p "${OUT}"
images=()
while read -r adapter; do
  images+=("${adapter}=$(image_of "${adapter}")")
  print_capabilities "${adapter}" >"${OUT}/${adapter}.capabilities.json"
done < <(printf '%s\n' "${clients[@]}" "${servers[@]}" | awk '!seen[$0]++')
pids=()
for server in "${servers[@]}"; do
  for client in "${clients[@]}"; do
    mkdir -p "${OUT}/${client}-${server}"
    # Documents of an earlier run must not count for this one.
    rm -f "${OUT:?}/${client:?}-${server:?}"/*.json "${OUT:?}/${client:?}-${server:?}"/*.log
  done
  against "${server}" &
  pids+=("$!")
done
for pid in "${pids[@]}"; do wait "${pid}"; done

python3 scripts/plus-results.py results "${OUT}" "${started}" \
  "VERSION=${VERSION} BUILD_PLATFORM=${BUILD_PLATFORM} FIXTURE=${FIXTURE:-} SERVERS='${servers[*]}' scripts/plus-interop.sh ${clients[*]}" \
  "$(IFS=,; echo "${images[*]}")" "$(IFS=,; echo "${clients[*]}")" "$(IFS=,; echo "${servers[*]}")" "${fixtures[@]}"
echo "[plus-interop] ${clients[*]}: passed"
