.PHONY: all ingest validate analysis lint test

# One entry point: rebuild warehouse, check, and produce results from raw data.
all: ingest lint test analysis

ingest:
	python download_data.py
	python run.py

lint:
	ruff check .

test:
	python -m pytest -q

validate: test

analysis:
	python analyse.py
