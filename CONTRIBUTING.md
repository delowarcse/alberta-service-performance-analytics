# Contributing

Thank you for considering a contribution. Bug reports, questions, documentation fixes, new KPI templates and code are all welcome.

## Set up

```bash
git clone https://github.com/delowarcse/alberta-service-performance-analytics
cd alberta-service-performance-analytics
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev,docs]"
```

## Check your change

```bash
make lint      # ruff check and format check
make test      # pytest with coverage
make demo-ci   # every step on the bundled sample, about half a minute
make docs      # build the documentation site
```

On Windows without `make`, run the commands from the Makefile directly, for example `python -m pytest --cov=serviceperf`.

While iterating, run one file: `python -m pytest tests/test_metrics.py`.

If you change the demo KPI file or a fact, regenerate the KPI dictionary and data model pages, which a test compares with the generator:

```bash
perf docs --config configs/demo.yaml --out docs
```

## Submit

1. Open an issue first for anything larger than a small fix, so we can agree on the approach.
2. Create a branch, make focused commits with clear messages, and add or update tests.
3. Keep the rules of the project:
   - public or synthetic data only; never commit personal or confidential information;
   - every number in the README or docs must come from running the code;
   - everything must keep working offline; anything that calls an external service is opt-in;
   - one KPI file drives the computation, the dashboard and the docs, so a KPI is never defined twice;
   - plain ASCII in documentation.
4. Open a pull request and fill in the template. CI must pass.

## Good first issues

Issues labelled `good first issue` are small and self-contained, with pointers to the files involved. Comment on one to claim it.

## Releasing (maintainers)

1. Update `CHANGELOG.md` and the version in `pyproject.toml` and `src/serviceperf/__init__.py`.
2. Tag `vX.Y.Z` and publish a GitHub release. The release workflow builds the package and publishes it to PyPI through trusted publishing, and Zenodo archives the release with a DOI.
