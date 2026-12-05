FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY tests/ ./tests/
COPY data/ ./data/

RUN pip install --no-cache-dir -e ".[dev]"

CMD ["python", "-m", "bond_engine.cli", "--input", "data/sample_portfolio.json", "--benchmark"]
