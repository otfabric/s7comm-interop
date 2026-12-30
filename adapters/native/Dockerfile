# Multi-stage native Snap7 server.
# Build from repository root (linux/amd64 or linux/arm64):
#   docker buildx build --platform=linux/amd64 -f adapters/native/Dockerfile -t s7comm-interop-native:local .

ARG DEBIAN_DIGEST=sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c

FROM debian:bookworm-slim@${DEBIAN_DIGEST} AS snap7-build

ARG SNAP7_REPO=https://github.com/davenardella/snap7.git
ARG SNAP7_REVISION=30f37da3114024a71ba93f7fd855c680b97a406f
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      git \
      g++ \
      make \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git clone "${SNAP7_REPO}" snap7 \
    && cd snap7 \
    && git checkout --detach "${SNAP7_REVISION}" \
    && test "$(git rev-parse HEAD)" = "${SNAP7_REVISION}"

# Upstream's own makefile, for every architecture. Nothing of Snap7 is patched
# (AGENTS.md rule 6).
WORKDIR /src/snap7/build/linux
RUN make all \
    && test -z "$(git -C /src/snap7 status --porcelain --untracked-files=no)" \
    && git -C /src/snap7 rev-parse HEAD > /src/snap7/REVISION

FROM debian:bookworm-slim@${DEBIAN_DIGEST} AS adapter-build

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      cmake \
      g++ \
      make \
      nlohmann-json3-dev \
      pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY --from=snap7-build /src/snap7 /src/snap7
COPY adapters/native /src/adapter

WORKDIR /src/adapter/build
RUN cmake .. \
      -DSNAP7_REVISION="$(cat /src/snap7/REVISION)" \
      -DCMAKE_BUILD_TYPE=Release \
      -DSNAP7_ROOT=/src/snap7 \
      -DSNAP7_LIB_DIR=/src/snap7/build/bin/linux \
    && cmake --build . --config Release \
    && cmake --install . --prefix /opt/s7comm-interop

FROM debian:bookworm-slim@${DEBIAN_DIGEST} AS runtime

# Take the Debian security updates the pinned base image does not carry yet.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
      bash \
      ca-certificates \
      libcap2-bin \
      libstdc++6 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --create-home --home-dir /home/snap \
         --shell /usr/sbin/nologin snap

COPY --from=snap7-build /src/snap7/build/bin/linux/libsnap7.so /usr/local/lib/libsnap7.so
COPY --from=snap7-build /src/snap7/lgpl-3.0.txt /usr/share/doc/snap7/lgpl-3.0.txt
COPY --from=adapter-build /opt/s7comm-interop/bin/s7comm-interop-native /usr/local/bin/s7comm-interop-native

RUN echo "/usr/local/lib" > /etc/ld.so.conf.d/snap7.conf \
    && ldconfig \
    && setcap 'cap_net_bind_service=+ep' /usr/local/bin/s7comm-interop-native \
    && mkdir -p /run/snap-interop /fixtures \
    && chown snap:snap /run/snap-interop

ENV SNAP_INTEROP_FIXTURE=/fixtures/basic-db.compiled.json \
    SNAP_INTEROP_LISTEN_ADDRESS=0.0.0.0 \
    SNAP_INTEROP_PORT=102 \
    SNAP_INTEROP_LOG_FORMAT=json \
    SNAP_INTEROP_STATE_PATH=/run/snap-interop/state.json \
    LD_LIBRARY_PATH=/usr/local/lib

USER snap
EXPOSE 102

HEALTHCHECK --interval=2s --timeout=2s --start-period=5s --retries=15 \
  CMD bash -c 'exec 3<>/dev/tcp/127.0.0.1/$SNAP_INTEROP_PORT'

ENTRYPOINT ["/usr/local/bin/s7comm-interop-native"]
