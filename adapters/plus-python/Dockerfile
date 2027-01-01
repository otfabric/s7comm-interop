# s7commplus-python, its emulator and its client, for S7comm-plus over TLS.
# Build from repository root:
#   docker buildx build --platform=linux/amd64 \
#     -f adapters/plus-python/Dockerfile -t s7comm-interop-plus-python:local .
#
# The image is not published (versions.yaml, published: false; docs/adr/0007).
# Nothing of the package is copied into this repository or patched: pip takes the
# wheels of requirements.txt, each pinned by its hash.

ARG PYTHON_DIGEST=sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

FROM python:3.13-slim@${PYTHON_DIGEST}

# Take the Debian security updates the pinned base image does not carry yet.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends bash libcap2-bin \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --create-home --home-dir /home/snap \
         --shell /usr/sbin/nologin snap \
    && mkdir -p /run/snap-interop /fixtures \
    && chown snap:snap /run/snap-interop

# Set only by make candidate-plus-python: another release, without hashes.
ARG CANDIDATE_VERSION=
COPY adapters/plus-python/requirements.txt /tmp/requirements.txt
# pip is not needed at runtime, and its vendored libraries do not ship.
RUN if [ -n "$CANDIDATE_VERSION" ]; then \
      pip install --no-cache-dir --disable-pip-version-check --only-binary=:all: "s7commplus==$CANDIDATE_VERSION"; \
    else \
      pip install --no-cache-dir --disable-pip-version-check --only-binary=:all: \
        --require-hashes -r /tmp/requirements.txt; \
    fi \
    && rm /tmp/requirements.txt \
    && pip uninstall -y --root-user-action=ignore pip

# The package names two sources under other licences; the image has all the texts.
RUN set -eu; \
    site="$(python -c 'import s7commplus, pathlib; print(pathlib.Path(s7commplus.__file__).parent)')"; \
    mkdir -p /licenses/s7commplus /licenses/S7CommPlusDriver; \
    cp "$site/v1_session_key/LICENSE-HarpoS7" /licenses/s7commplus/; \
    cp "$site/zlib_dicts/NOTICE-S7CommPlusDriver" /licenses/S7CommPlusDriver/NOTICE; \
    cp /usr/share/common-licenses/LGPL-3 /usr/share/common-licenses/GPL-3 /licenses/S7CommPlusDriver/; \
    for name in s7commplus cryptography cffi pycparser; do \
      mkdir -p "/licenses/$name"; \
      find "$site/.." -path "*/$name-*.dist-info/*" -name 'LICENSE*' -not -name 'LICENSE-HarpoS7' \
        -exec cp {} "/licenses/$name/" \; ; \
      test -n "$(ls "/licenses/$name")"; \
    done

WORKDIR /app
COPY adapters/plus-python/s7plus_interop /app/s7plus_interop

# Port 102 without root. Permitted, not effective: the server raises it (capability.py),
# and a client starts without it.
RUN setcap 'cap_net_bind_service=p' /usr/local/bin/python3.13

ENV SNAP_INTEROP_FIXTURE=/fixtures/session.json \
    SNAP_INTEROP_LISTEN_ADDRESS=0.0.0.0 \
    SNAP_INTEROP_PORT=102 \
    SNAP_INTEROP_LOG_FORMAT=json \
    SNAP_INTEROP_STATE_PATH=/run/snap-interop/state.json \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER snap
EXPOSE 102

HEALTHCHECK --interval=2s --timeout=2s --start-period=5s --retries=15 \
  CMD bash -c 'exec 3<>/dev/tcp/127.0.0.1/$SNAP_INTEROP_PORT'

ENTRYPOINT ["python", "-m", "s7plus_interop.main"]
