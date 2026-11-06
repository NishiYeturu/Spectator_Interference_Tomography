# SIT v0.1 — reproducible build targets.
# Every number in the paper, README and career notes is produced by one of these targets.

PYTHON ?= python3
PIP ?= $(PYTHON) -m pip
SRC := src/sit
COV_MIN ?= 90

.PHONY: help install lock lint format typecheck test test-all test-slow test-e2e reproduce-smoke reproduce-all \
        data testbed-cpu figures paper verify-refs clean

help:
	@echo "SIT v0.1 targets"
	@echo "  make install          install package with dev + eval extras (editable)"
	@echo "  make lint             ruff lint + format check"
	@echo "  make typecheck        mypy --strict on src/sit"
	@echo "  make test             fast test suite with coverage gate (>= $(COV_MIN)% on core)"
	@echo "  make test-all         include slow statistical tests"
	@echo "  make test-slow        only the slow tests (exhaustive theory checks, about 1 min)"
	@echo "  make test-e2e         GPU harness end to end on the fake engine (about 4 min)"
	@echo "  make reproduce-smoke  end-to-end pipeline on the bundled sample (< 2 min)"
	@echo "  make reproduce-all    every experiment, table and figure from saved raw data"
	@echo "  make data             download public datasets (checksummed)"
	@echo "  make testbed-cpu      run the real CPU LLM-serving testbed (hours)"
	@echo "  make paper            build the paper PDFs"
	@echo "  make verify-refs      re-verify every DOI/arXiv ID in paper/references.bib"

install:
	$(PIP) install -e ".[dev,eval,testbed]"

lock:
	uv pip compile pyproject.toml --universal --python-version 3.10 \
	  --extra dev --extra eval --extra testbed -o requirements-lock.txt

lint:
	$(PYTHON) -m ruff check src tests experiments scripts
	$(PYTHON) -m ruff format --check src tests experiments scripts

format:
	$(PYTHON) -m ruff format src tests experiments scripts
	$(PYTHON) -m ruff check --fix src tests experiments scripts

typecheck:
	$(PYTHON) -m mypy

test:
	$(PYTHON) -m pytest -m "not slow and not e2e" --cov=sit --cov-report=term --cov-fail-under=$(COV_MIN)

test-all:
	$(PYTHON) -m pytest -m "not e2e" --cov=sit --cov-report=term

test-slow:
	$(PYTHON) -m pytest -m slow

test-e2e:
	$(PYTHON) -m pytest -m e2e

reproduce-smoke:
	$(PYTHON) -m experiments.smoke

reproduce-all:
	$(PYTHON) -m experiments.reproduce_all

data:
	$(PYTHON) -m scripts.data.download_all

testbed-cpu:
	bash scripts/cpu_testbed/run_campaign.sh

figures:
	$(PYTHON) -m experiments.make_figures

paper:
	$(MAKE) -C paper

verify-refs:
	$(PYTHON) -m scripts.verify_references paper/references.bib

clean:
	rm -rf build dist .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
