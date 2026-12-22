FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Every image runs as uid 1000, so they can share files in ./uploads
RUN useradd --create-home --uid 1000 app

# No ODBC driver: the app reaches the database only through the API
# Dependency files first for layer caching
COPY --from=uv /uv /bin/uv
COPY pyproject.toml uv.lock ./
COPY src/ ./src/
COPY importer/pyproject.toml ./importer/pyproject.toml
RUN uv sync --frozen --no-dev --package open-dateaubase --extra app

# Copy app source, its theme and schema dictionary (used by schema_registry at runtime)
COPY app/ ./app/
COPY .streamlit/ ./.streamlit/
COPY schema_dictionary/ ./schema_dictionary/

# Default API URL for Docker Compose networking (overridable via environment)
ENV API_BASE_URL="http://api:8000/api/v1"

USER app
EXPOSE 8501

CMD ["streamlit", "run", "app/Home.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]
