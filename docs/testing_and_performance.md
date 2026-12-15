# Verification

Run from an activated environment at the repository root.

```sh
python -m pip install .
python -m unittest discover -s tests -v
python benchmarks/phase3.py --rows 1000
python examples/transaction_demo.py
```

For a packaging check, clone the local branch into a temporary directory, create a fresh venv, install with pip without editable mode and run both console scripts from outside the source tree. Verify the JS and CSS URLs and reopen a database created with the demo script. Use a new database for each demo run.

The suite includes historical tests, injected WAL failures, a subprocess exit, bounded concurrent operations and Phase 3 HTTP, storage, isolation, parsing and planning checks. The optional browser test requires Playwright and Chromium only for testing.

```sh
python -m pip install playwright
python -m playwright install chromium
python tests/studio_browser.py
```

The browser script starts its own temporary server and database. It exercises new databases, sample data, grouping, plan inspection, literal-preserving formatting, analysis, the index and page inspectors, tab independence, rollback, both labs and switching.

See [measured results](../README.md#measurements-and-limits). The Phase 3 lab validates every answer against the scan for the same predicate. Times include SQL processing and exclude network and display work. Original benchmark scripts are separate historical experiments.
