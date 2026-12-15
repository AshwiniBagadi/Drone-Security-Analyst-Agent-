# Scaffold Dockerfile for Render. NOT yet built or tested (Docker is not installed locally).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md ./
COPY src ./src
COPY dashboard ./dashboard
COPY data ./data
COPY config ./config
RUN pip install --no-cache-dir --no-deps .

# Render supplies $PORT. No API key required: the app must fall back to the mock LLM client.
ENV PORT=8501
EXPOSE 8501
CMD ["sh", "-c", "streamlit run dashboard/app.py --server.port=${PORT} --server.address=0.0.0.0"]
