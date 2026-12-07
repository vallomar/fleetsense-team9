.DEFAULT_GOAL := help
.PHONY: help all ingest validate analysis lint test lock

help: ## Show this list of commands
	@grep -E '^[a-z-]+:.*## ' Makefile | sed -E 's/:.*## /\t/'

all: ingest lint test analysis ## One entry point: rebuild warehouse, check, and produce results from raw data

ingest: ## Download source data and load the warehouse
	python download_data.py
	python run.py

lint: ## Run ruff
	ruff check .

test: ## Run pytest
	python -m pytest -q

validate: test ## Alias for test

analysis: ## Build charts and reports
	python analyse.py

lock: ## Regenerate requirements.lock from requirements*.txt
	uv pip compile requirements.txt requirements-dev.txt --python-version 3.11 --generate-hashes -o requirements.lock
