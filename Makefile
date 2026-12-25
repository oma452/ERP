# One-command entry points for the seed validator and the API that serves it.
#
#   make install    create .venv and install every dependency
#   make test       both test suites
#   make lint       ruff over the whole repository (config in ruff.toml)
#   make coverage   both suites, with the coverage floors enforced
#   make eval       the query harness on the gold set (test half no longer blind), 85% gate enforced
#   make validate   the validation CLI against demo/factory_seed.json
#   make benchmark  fault-injection benchmark, writes docs/FAULT_INJECTION_BENCHMARK.md
#   make run        serve the API on http://127.0.0.1:8000
#
# Every target below was run from a clean checkout of this package on
# 2026-12-24; the numbers each one prints are the ones quoted in the READMEs.

PYTHON ?= python3
VENV ?= .venv
# absolute, so every target works from whichever directory it changes into and
# so `make test VENV=/path/to/other-venv` uses that interpreter
PY := $(abspath $(VENV))/bin/python
VALIDATION := validation
SERVICE := service

# Measured on 2026-12-25: engine 95.08%, API 96.29%. The floors (92/93) sit
# 3.1 and 3.3 points under, so a real regression fails the build and ordinary
# refactoring does not.
VALIDATION_FLOOR ?= 92
SERVICE_FLOOR ?= 93
EVAL_FLOOR ?= 0.85

DATABASE_URL ?= sqlite:///./factory.db
SEED ?= ../demo/factory_seed.json
PORT ?= 8000

.PHONY: install test lint coverage eval validate benchmark run clean

install:
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -e ./$(VALIDATION) -r $(SERVICE)/requirements-dev.txt
	$(PY) -m pip install -r $(VALIDATION)/requirements-dev.txt

test:
	cd $(VALIDATION) && $(PY) -m pytest
	cd $(SERVICE) && PYTHONPATH=../$(VALIDATION) $(PY) -m pytest

lint:
	$(PY) -m ruff check .

coverage:
	cd $(VALIDATION) && $(PY) -m pytest --cov=erp_validation --cov-report=term-missing \
		--cov-fail-under=$(VALIDATION_FLOOR)
	cd $(SERVICE) && PYTHONPATH=../$(VALIDATION) $(PY) -m pytest --cov=app \
		--cov-report=term-missing --cov-fail-under=$(SERVICE_FLOOR)

eval:
	cd $(SERVICE) && PYTHONPATH=../$(VALIDATION) $(PY) -m eval.run_eval --fail-under $(EVAL_FLOOR)

validate:
	cd $(SERVICE) && PYTHONPATH=../$(VALIDATION) $(PY) -m erp_validation.cli --seed $(SEED)

benchmark:
	cd $(VALIDATION) && $(PY) -m erp_validation.cli --seed ../demo/factory_seed.json --benchmark --benchmark-out ../docs/FAULT_INJECTION_BENCHMARK.md

run:
	cd $(SERVICE) && ERP_DATABASE_URL=$(DATABASE_URL) ERP_SEED_PATH=$(SEED) \
		PYTHONPATH=../$(VALIDATION) $(PY) -m uvicorn app.main:app --host 127.0.0.1 --port $(PORT)

clean:
	rm -rf $(VENV) .ruff_cache .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -f $(SERVICE)/factory.db
