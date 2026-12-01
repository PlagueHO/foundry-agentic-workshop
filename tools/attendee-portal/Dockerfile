# Container image for the Attendee Onboarding Portal.
FROM python:3.14-slim

# Install uv from the official distroless image.
COPY --from=ghcr.io/astral-sh/uv:0.11.25 /uv /usr/local/bin/uv

WORKDIR /app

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

COPY src/ ./src/

# Add the venv to PATH so uvicorn resolves from the venv.
ENV PATH="/app/.venv/bin:$PATH"

ENV PORT=8000
EXPOSE 8000

CMD ["uvicorn", "src.app:app", "--host", "0.0.0.0", "--port", "8000"]
