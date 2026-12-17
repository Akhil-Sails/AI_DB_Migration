FROM python:3.13-slim AS base

WORKDIR /app

# System deps for pyodbc + Microsoft ODBC Driver 18 for SQL Server (Debian 12)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    gnupg \
    unixodbc \
    unixodbc-dev \
    && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
       | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
    && curl -fsSL https://packages.microsoft.com/config/debian/12/prod.list \
       > /etc/apt/sources.list.d/mssql-release.list \
    && apt-get update \
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 \
    && rm -rf /var/lib/apt/lists/*

# Install uv
RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock* ./

# ── Production stage ───────────────────────────────────────────────────────
FROM base AS production

RUN uv sync --frozen --no-dev

COPY . .

RUN mkdir -p .agenticdbmigrator

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "app.main:socket_app", "--host", "0.0.0.0", "--port", "8000"]

# ── Development stage (hot-reload) ─────────────────────────────────────────
FROM base AS development

RUN uv sync --frozen

COPY . .

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "app.main:socket_app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
