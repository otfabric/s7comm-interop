#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Every client adapter against every server adapter.
#
# Usage: interop-clients.sh [adapter...]        default: native python
#
# Each case of tests/cases.tsv: a fresh server, then the client's `run-fixture`,
# judged by `interop-probe judge`. Each operation of
# tests/client-operations.tsv: every client asks the same server, and
# scripts/client-results.py compares what they saw, and wants a success where
# tests/expected-refusals.tsv does not say otherwise. The documents land in
# CLIENT_REPORT_DIR/<client>-<server>/ and CLIENT_REPORT_DIR/results.json
# (interop-result-v1), which decides: a fail, an infra-error, a stale entry of
# tests/known-client-differences.tsv, a result that is unsupported and not listed in
# tests/expected-unsupported.tsv (or listed and no longer so), or no pass fails the run.
#
# A client shares the network namespace of its server, so no port is
# published and the pairs with different servers run at the same time.
#
# Environment: VERSION (local or a release tag), ADAPTER_IMAGE_<adapter>,
# SERVERS (the servers, when they are not the clients: an image without the
# client role, such as otfabric), BUILD_PLATFORM, CLIENT_REPORT_DIR (default
# reports/clients), FIXTURE (one fixture ID, then no operations), PROBE.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
# shellcheck source=scripts/lib.sh
source scripts/lib.sh

adapters=("$@")
[[ $# -gt 0 ]] || adapters=(native python)
read -ra servers <<<"${SERVERS:-${adapters[*]}}"
OUT="${CLIENT_REPORT_DIR:-reports/clients}"
# A run that stops early leaves no result of an earlier one.
rm -f "${OUT:?}/results.json"
require_tools
trap cleanup EXIT

against() { # <server>: every client and case
  local server="$1" client cid id args rc
  while read -r id; do
    for client in "${adapters[@]}"; do
      cid=$(start_server "${server}" "" "${id}")
      wait_ready "${cid}" || true
      rc=0
      run_client "${client}" "${cid}" "${OUT}/${client}-${server}/${id}.json" \
        run-fixture --fixture "/fixtures/${id}.compiled.json" || rc=$?
      "${PROBE}" judge --fixture "fixtures/compiled/${id}.compiled.json" --server "${server}" \
        --observed "${OUT}/${client}-${server}/${id}.json" \
        --out "${OUT}/${client}-${server}/${id}.judged" >/dev/null 2>&1 || true
      log "${client} -> ${server} ${id}: client exit ${rc}"
      stop_server "${cid}"
    done
  done < <(cases)
  [[ -z "${FIXTURE:-}" ]] || return 0
  cid=$(start_server "${server}" "" out-of-range)
  wait_ready "${cid}" || true
  while IFS=$'\t' read -r id args _; do
    for client in "${adapters[@]}"; do
      rc=0
      # shellcheck disable=SC2086 # the options of the case, split on purpose
      run_client "${client}" "${cid}" "${OUT}/${client}-${server}/op-${id}.json" ${args} || rc=$?
      log "${client} -> ${server} ${id}: client exit ${rc}"
    done
  done < <(grep -vE '^[[:space:]]*(#|$)' tests/client-operations.tsv)
  stop_server "${cid}"
}

started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
mkdir -p "${OUT}"
# What a client declares, it must be able to do.
for client in "${adapters[@]}"; do print_capabilities "${client}" >"${OUT}/${client}.capabilities.json"; done
pids=()
for server in "${servers[@]}"; do
  for client in "${adapters[@]}"; do
    mkdir -p "${OUT}/${client}-${server}"
    # Documents of an earlier run must not count for this one.
    rm -f "${OUT}/${client}-${server}"/*.json "${OUT}/${client}-${server}"/*.judged
  done
  against "${server}" &
  pids+=("$!")
done
for pid in "${pids[@]}"; do wait "${pid}"; done

images=()
while read -r adapter; do
  images+=("${adapter}=$(image_of "${adapter}")")
done < <(printf '%s\n' "${adapters[@]}" "${servers[@]}" | awk '!seen[$0]++')
ids=()
while read -r id; do ids+=("${id}"); done < <(cases)
python3 scripts/client-results.py "${OUT}" "${started}" \
  "VERSION=${VERSION} BUILD_PLATFORM=${BUILD_PLATFORM} FIXTURE=${FIXTURE:-} SERVERS='${servers[*]}' scripts/interop-clients.sh ${adapters[*]}" \
  "$(IFS=,; echo "${images[*]}")" --clients "$(IFS=,; echo "${adapters[*]}")" --servers "$(IFS=,; echo "${servers[*]}")" "${ids[@]}"
echo "[interop-clients] ${adapters[*]}: passed"
