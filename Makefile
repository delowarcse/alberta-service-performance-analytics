# Shortcuts for Linux and macOS. On Windows, run the perf command shown in
# each recipe directly: perf demo works the same everywhere.
PY ?= python
SRC = src tests scripts app

.PHONY: install test lint format demo demo-ci data full docs clean

install:  ## the package, with the tools for tests and docs
	$(PY) -m pip install -e ".[dev,docs]"

test:  ## the tests, with coverage
	$(PY) -m pytest --cov=serviceperf --cov-report=term-missing

lint:  ## style and formatting checks
	ruff check $(SRC)
	ruff format --check $(SRC)

format:
	ruff format $(SRC)
	ruff check --fix $(SRC)

demo:  ## everything on the bundled sample, then the dashboard
	perf demo

demo-ci:  ## the same without opening the dashboard
	perf demo --no-dashboard

data:  ## the full open datasets (about two million rows)
	perf download

full: data  ## everything on the full data
	perf synth
	perf run --config configs/full.yaml

docs:
	mkdocs build --strict

clean:
	rm -rf outputs site perf-demo .pytest_cache .ruff_cache .coverage htmlcov
