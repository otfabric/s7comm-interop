# The s7comm-java libraries of monindo behind the container contract: server and
# client, classic S7comm and S7comm-plus over TLS.
# Build from repository root:
#   docker buildx build --platform=linux/amd64 -f adapters/java/Dockerfile -t s7comm-interop-java:local .
#
# AGPL-3.0-only, this directory included (LICENSE). The image is not published
# (versions.yaml, published: false; docs/adr/0007). Nothing of the libraries is
# copied into this repository or patched: the sources come from the pinned
# commits at build time, and are in the image under /usr/src.

ARG JDK_DIGEST=sha256:94b1944cddd1829ecf6adec6f7b0dd9eb8727320d91309cf053ee9429baf5630
ARG JRE_DIGEST=sha256:24993b031606539deb2743c4623a63285995177fcabbf8f99378a241dddab5f7

FROM eclipse-temurin:21-jdk-noble@${JDK_DIGEST} AS build

ARG JAVA_REPO=https://github.com/monindo
ARG JAVA_VERSION=0.2.2
ARG JAVA_COMMON_REVISION=3c54633aa0893e92bdd2dd0f8a760b3301f5801e
ARG JAVA_CLIENT_REVISION=de97b97183e895ef9d96cb96c2e98899b9c3853e
ARG JAVA_SERVER_REVISION=db2ae8efe70270737a3b58807827f77f26b648c6

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

WORKDIR /usr/src
RUN set -eu; \
    for pin in "common ${JAVA_COMMON_REVISION}" "client ${JAVA_CLIENT_REVISION}" "server ${JAVA_SERVER_REVISION}"; do \
      name="s7comm-java-${pin% *}"; commit="${pin#* }"; \
      git init -q "${name}"; \
      git -C "${name}" fetch -q --depth 1 "${JAVA_REPO}/${name}.git" "${commit}"; \
      git -C "${name}" checkout -q --detach FETCH_HEAD; \
      test "$(git -C "${name}" rev-parse HEAD)" = "${commit}"; \
      test "$(sed -n 's,^    <version>\(.*\)</version>,\1,p' "${name}/pom.xml" | head -1)" = "${JAVA_VERSION}"; \
    done

COPY adapters/java /usr/src/adapter

# The libraries' own build needs Maven and its plugins; the sources need only javac.
RUN set -eu; \
    mkdir -p /opt/s7interop/lib /tmp/classes; \
    for name in common client server; do \
      find "s7comm-java-${name}/src/main/java" -name '*.java' > /tmp/sources; \
      javac --release 21 -Xlint:-module -d "/tmp/classes/${name}" -p /opt/s7interop/lib @/tmp/sources; \
      jar --create --file "/opt/s7interop/lib/s7comm-${name}.jar" -C "/tmp/classes/${name}" .; \
    done; \
    javac --release 21 -Xlint:all -Werror -d /tmp/classes/adapter -cp '/opt/s7interop/lib/*' \
      adapter/src/io/otfabric/s7interop/*.java; \
    jar --create --file /opt/s7interop/lib/adapter.jar -C /tmp/classes/adapter .; \
    javac --release 21 -Xlint:all -Werror -d /tmp/classes/test -cp '/opt/s7interop/lib/*' \
      adapter/test/io/otfabric/s7interop/SelfTest.java; \
    java -cp '/opt/s7interop/lib/*:/tmp/classes/test' io.otfabric.s7interop.SelfTest; \
    for name in common client server; do \
      mkdir -p "/licenses/s7comm-java-${name}"; \
      cp "s7comm-java-${name}/LICENSE" "s7comm-java-${name}/NOTICE" "/licenses/s7comm-java-${name}/"; \
      rm -rf "s7comm-java-${name}/.git"; \
    done; \
    mkdir -p /licenses/adapter; cp adapter/LICENSE /licenses/adapter/; \
    printf '%s\n' \
      "-Ds7interop.version=${JAVA_VERSION}" \
      "-Ds7interop.common=${JAVA_COMMON_REVISION}" \
      "-Ds7interop.client=${JAVA_CLIENT_REVISION}" \
      "-Ds7interop.server=${JAVA_SERVER_REVISION}" > /opt/s7interop/jvm.options

FROM eclipse-temurin:21-jre-noble@${JRE_DIGEST} AS runtime

# Take the Ubuntu security updates the pinned base image does not carry yet.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends bash libcap2-bin util-linux \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --create-home --home-dir /home/snap --shell /usr/sbin/nologin snap \
    && mkdir -p /run/snap-interop /fixtures \
    && chown snap:snap /run/snap-interop

COPY --from=build /opt/s7interop /opt/s7interop
COPY --from=build /licenses /licenses
COPY --from=build /usr/src /usr/src
COPY adapters/java/s7comm-interop-java /usr/local/bin/s7comm-interop-java

# Port 102 without root. A capability on the java program itself would keep it
# from finding its libraries, so this copy of setpriv hands it on, to a server only.
RUN cp /usr/bin/setpriv /usr/local/bin/s7interop-setpriv \
    && setcap 'cap_net_bind_service=p' /usr/local/bin/s7interop-setpriv

ENV SNAP_INTEROP_FIXTURE=/fixtures/basic-db.compiled.json \
    SNAP_INTEROP_LISTEN_ADDRESS=0.0.0.0 \
    SNAP_INTEROP_PORT=102 \
    SNAP_INTEROP_LOG_FORMAT=json \
    SNAP_INTEROP_STATE_PATH=/run/snap-interop/state.json

USER snap
EXPOSE 102

HEALTHCHECK --interval=2s --timeout=2s --start-period=5s --retries=15 \
  CMD bash -c 'exec 3<>/dev/tcp/127.0.0.1/$SNAP_INTEROP_PORT'

ENTRYPOINT ["/usr/local/bin/s7comm-interop-java"]
