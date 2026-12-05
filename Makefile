.PHONY: install test run bench api docker-build docker-run

install:
	pip install -e ".[dev]"

test:
	pytest

run:
	python -m bond_engine.cli --input data/sample_portfolio.json --benchmark

bench:
	python -m bond_engine.cli --input data/sample_portfolio.json --benchmark --batch-size 1000

api:
	uvicorn bond_engine.api:app --host 0.0.0.0 --port 8000

docker-build:
	docker build -t yubi-bond-engine:latest .

docker-run: docker-build
	docker run --rm yubi-bond-engine:latest
