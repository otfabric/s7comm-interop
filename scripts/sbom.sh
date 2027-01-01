#!/usr/bin/env bash
# Generate SPDX + CycloneDX SBOMs for source and (optionally) local images.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${root}"

OUT="${SBOM_OUT:-dist/sbom}"
mkdir -p "${OUT}"

SYFT_IMAGE="${SYFT_IMAGE:-anchore/syft:v1.22.0}"

run_syft() {
  local target="$1"
  local spdx="$2"
  local cdx="$3"
  docker run --rm \
    -v "${root}:/work:ro" \
    -v "${root}/${OUT}:/out" \
    -w /work \
    "${SYFT_IMAGE}" \
    "${target}" \
    -o "spdx-json=/out/$(basename "${spdx}")" \
    -o "cyclonedx-json=/out/$(basename "${cdx}")"
}

echo "==> source SBOM (repository tree)"
run_syft dir:. "${OUT}/source.spdx.json" "${OUT}/source.cdx.json"

image_sbom() { # <name> <image>
  if ! docker image inspect "$2" >/dev/null 2>&1; then
    echo "skip $1 image SBOM (image not present; build with make $1)"
    return 0
  fi
  echo "==> $1 image SBOM"
  # syft needs access to the host docker daemon for local images
  docker run --rm \
    -v /var/run/docker.sock:/var/run/docker.sock \
    -v "${root}/${OUT}:/out" \
    "${SYFT_IMAGE}" \
    "docker:$2" \
    -o "spdx-json=/out/$1.spdx.json" \
    -o "cyclonedx-json=/out/$1.cdx.json"
}

image_sbom native "${NATIVE_IMAGE:-s7comm-interop-native:local}"
image_sbom python "${PYTHON_IMAGE:-s7comm-interop-python:local}"
image_sbom java "${JAVA_IMAGE:-s7comm-interop-java:local}"
image_sbom plus-python "${PLUS_PYTHON_IMAGE:-s7comm-interop-plus-python:local}"

echo "==> copying version manifest"
cp versions.yaml "${OUT}/versions.yaml"

echo "SBOMs written under ${OUT}/"
ls -la "${OUT}"
