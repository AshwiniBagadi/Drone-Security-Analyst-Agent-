# AERIS public demo image: read-only, offline mock, simulated data. No API key is needed.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml README.md ./
COPY src ./src
COPY dashboard ./dashboard
COPY .streamlit ./.streamlit
COPY config ./config
COPY data/raw ./data/raw
RUN pip install --no-deps . && rm -rf build src/*.egg-info

# Run as an unprivileged user; only the database directory is writable.
RUN useradd --create-home --uid 10001 aeris && mkdir -p /app/var && chown aeris /app/var
USER aeris

# Demo mode is the default of the image. The database is rebuilt from data/raw on every new
# container: nothing stored here is persistent.
ENV AERIS_DEMO_MODE=true AERIS_DB_PATH=/app/var/aeris.db PORT=8501
EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/_stcore/health', timeout=4)"

# Seed once before serving (also checks SQLite FTS5); the host may supply $PORT.
CMD ["sh", "-c", "python -m aeris.app.prepare && exec streamlit run dashboard/app.py --server.port=${PORT} --server.address=0.0.0.0"]
