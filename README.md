# S&P 500 Ranker — automated GitHub Pages site

The repository root homepage is the attached single-file `sp500-ranker.html`, preserved as the design and interaction template. `index.html` is regenerated from `src/template.html` on every successful weekday refresh.

## Repository layout

- `index.html` — generated website served by GitHub Pages from `main` / root.
- `src/template.html` — original HTML/CSS/JS page with data and date placeholders.
- `scripts/build.py` — downloads fundamentals and prices, validates the data, and renders the homepage.
- `scripts/requirements.txt` — Python dependencies.
- `.github/workflows/update.yml` — scheduled and manually triggered refresh.

## Data sources and attribution

Fundamentals and current constituents/sectors are read from the [datasets/s-and-p-500-companies-financials](https://github.com/datasets/s-and-p-500-companies-financials) CSV (CC BY-SA 4.0 attribution retained in the page footer) and the [datasets/s-and-p-500-companies](https://github.com/datasets/s-and-p-500-companies) constituent CSV.

Daily closing prices are downloaded with `yfinance`, which accesses unofficial Yahoo Finance data. Availability, throttling, accuracy, and terms can change; it is not a guaranteed production feed and Yahoo data use may be restricted for some commercial uses. For a documented provider, consider [Finnhub](https://finnhub.io/docs/api) or [Twelve Data](https://twelvedata.com/docs), store the API key as the GitHub Actions secret `PRICE_API_KEY`, and adapt the downloader to that provider's documented plan limits and terms.

The build fails before writing `index.html` if fundamentals validation fails or fewer than 90% of symbols have a daily close. The workflow commits the generated homepage only after a successful build, so a failed run leaves the previously published page live.

## Refresh schedule

GitHub Actions runs at `22:30 UTC` Monday–Friday and can also be started using **Actions → Update S&P 500 ranker → Run workflow**. Runs are serialized to avoid overlap.

GitHub may pause scheduled workflows in public repositories after about 60 days without repository activity. The weekday generated-page commits normally keep the repository active; if updates stop, check that Actions is enabled and manually run the workflow to reactivate the schedule.

## Run locally

```bash
python -m pip install -r scripts/requirements.txt
python scripts/build.py
```

The build requires network access to the two datasets CSVs and Yahoo Finance.
