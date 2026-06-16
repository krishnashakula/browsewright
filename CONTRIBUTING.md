# Contributing to Browsewright

Thanks for wanting to help! Browsewright is intent-in → action + structured-data-out,
run locally for pennies. Contributions that make it more accurate, cheaper, or
cover more sites are especially welcome.

## Dev setup

```bash
git clone https://github.com/krishnashakula/browsewright && cd browsewright
python -m venv .venv && . .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev,mcp]"
cp .env.example .env   # add your Anthropic key for live runs
```

## Before you push

```bash
ruff check browsewright tests examples       # lint
ruff format browsewright tests examples      # auto-format
pytest                                       # unit tests (no key/browser needed)
```

CI runs exactly these on Python 3.10–3.13, so if they pass locally they'll pass in CI.

## What makes a good PR

- **Keep polite mode the default.** Anything that bypasses bot protection
  (origin-IP discovery, ignoring robots.txt) must stay behind `--aggressive` /
  `polite=False` and be documented. See the ToS/legal note in the README.
- **Add a test** when the logic is testable without a live browser — diff/snapshot
  logic, schema handling, classifiers, pure helpers. Live-browser paths are exercised
  by `examples/batch_test.py` instead.
- **Cheapest path first.** New extraction features should prefer the pre-flight
  shortcuts (open API / archive) before spinning up Chrome.
- Update the README / docstrings if you change a flag or behavior.

## Good first issues

- A new pre-flight vendor signature (`config.py` → `VENDOR_HEADER_SIGS`).
- A new `bw-tasks` workflow on top of `extract_structured(url, schema)`.
- More sites in the benchmark (`examples/batch_test.py`).
- A provider-agnostic LLM backend (the calls are isolated in `cognition.py` /
  `schema_extract.py`) — this is the most-requested item.

By contributing you agree your work is licensed under the project's MIT license.
