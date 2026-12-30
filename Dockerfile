FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/agentsentinel UV_PYTHON_DOWNLOADS=never
WORKDIR /build
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups --no-install-project
COPY README.md LICENSE ./
COPY src src
RUN uv sync --frozen --no-default-groups --no-editable

FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
# nothing is installed here once it is built, and the pip of the base image has known vulnerabilities
RUN pip uninstall --yes --root-user-action ignore pip
COPY --from=build /opt/agentsentinel /opt/agentsentinel
# the only place to write in is a /tmp in memory, and the key that signs the checkpoints lasts as long as the container
ENV PATH=/opt/agentsentinel/bin:$PATH XDG_STATE_HOME=/tmp/state
USER 65532:65532
ENTRYPOINT ["agentsentinel"]
CMD ["--help"]
