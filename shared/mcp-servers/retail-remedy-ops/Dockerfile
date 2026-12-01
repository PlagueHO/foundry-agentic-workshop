# Container image for the Retail Remedy Operations MCP server.
# Built and published to its Azure Container App by `scripts/deploy-retail-remedy-ops-mcp-server.py`.
# The Container App is provisioned by default (AZURE_CONTAINER_APPS_DEPLOY). See the
# Module 06 README for details.
FROM python:3.14-slim

# Install uv from the official distroless image.
COPY --from=ghcr.io/astral-sh/uv:0.11.25 /uv /usr/local/bin/uv

WORKDIR /app

# Install dependencies first to leverage Docker layer caching.
COPY pyproject.toml uv.lock ./
ARG HTTP_PROXY
ARG HTTPS_PROXY
ARG ALL_PROXY
ARG NO_PROXY
ARG http_proxy
ARG https_proxy
ARG all_proxy
ARG no_proxy
RUN --mount=type=secret,id=cfs_index,required=false \
	if [ -s /run/secrets/cfs_index ]; then \
		set -eu; \
		uv export --frozen --no-dev --no-emit-project -o /tmp/requirements.txt; \
		uv venv .venv; \
		UV_DEFAULT_INDEX="$(cat /run/secrets/cfs_index)" UV_CACHE_DIR=/tmp/uv-cache \
			uv pip sync --python .venv/bin/python --require-hashes /tmp/requirements.txt; \
		rm -rf /tmp/requirements.txt /tmp/uv-cache; \
	else \
		uv sync --frozen --no-dev --no-install-project; \
	fi

# Copy the server source and its mock data.
COPY src/ ./src/

# Add the venv to PATH so the runtime python resolves from the venv.
ENV PATH="/app/.venv/bin:$PATH"

# The MCP server listens on this port; Azure Container Apps ingress targets it.
ENV RETAIL_REMEDY_OPS_MCP_SERVER_PORT=8080
EXPOSE 8080

CMD ["python", "src/server.py"]
