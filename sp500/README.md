# S&P 500 Ranker — automated static deployment

This project is installed under `/sp500/` in the existing `vortexsoldier99/shreyes-dasi-repository` so the repository's existing root-level resume website is preserved. GitHub Pages already serves `main` from the repository root.

Live page: https://vortexsoldier99.github.io/shreyes-dasi-repository/sp500/

## Files
- `index.html` — generated static page
- `src/template.html` — original single-file page with data placeholders
- `scripts/build.py` — fetches and validates fundamentals/prices, then renders the page
- `scripts/requirements.txt` — Python dependencies
- `.github/workflows/update.yml` — weekday refresh and manual-dispatch workflow (stored at repository root)

## Sources and caveats
Fundamentals are read from [datasets/s-and-p-500-companies-financials](https://github.com/datasets/s-and-p-500-companies-financials), credited in the footer under CC BY-SA 4.0. Current constituents and sector labels come from [datasets/s-and-p-500-companies](https://github.com/datasets/s-and-p-500-companies).

Daily closes use `yfinance`, which retrieves unofficial Yahoo Finance data. Availability, throttling, accuracy, and Yahoo's terms can change; it is not a guaranteed exchange-authorized production feed and is intended primarily for personal/research use. For a documented production alternative, consider [Finnhub](https://finnhub.io/docs/api) or [Twelve Data](https://twelvedata.com/docs), store the provider key as a GitHub Actions secret named `PRICE_API_KEY`, and adapt the price downloader to that provider's terms and rate limits.

The build fails on invalid JSON/schema, duplicate symbols, an unexpected company count, or price coverage below 90%. The workflow commits the generated file only after a successful build, preserving the currently published page on failure.

## Schedule
Runs at `22:30 UTC` Monday–Friday and supports `workflow_dispatch`. GitHub may pause scheduled workflows in public repositories after about 60 days without repository activity. Successful weekday page commits normally keep the repository active; if updates stop, check Actions is enabled and manually run the workflow to reactivate scheduling.

## Local build
```bash
python -m pip install -r sp500/scripts/requirements.txt
python sp500/scripts/build.py
```
Network access to both CSV sources and Yahoo Finance is required.
