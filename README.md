# Weekly Stock Sell-Signal Agent

Runs every Friday after the US market closes on GitHub Actions. It checks the positions in
`config.yaml` against a fixed set of trend and news rules, then opens a GitHub issue with
the report. **It never trades and never tells you to sell.** It only flags positions for
your own review.

- **The code handles the numbers.** It pulls a year of daily closes (yfinance) and computes
  the 50/200-day SMAs, the 200-day break (A1), the death cross (A2) and the 50-day dip (A3)
  in plain Python.
- **Claude handles the judgment.** Each week the Claude API with server-side web search reads
  the past 7 days of news per ticker and classifies the red flags B1–B3 as strict JSON.

See [`SPEC.md`](SPEC.md) for the full rule definitions.

## Setup

1. **Push this repo to GitHub.** A private repo is fine.
2. **Add your Anthropic API key as a secret.** Go to *Settings → Secrets and variables →
   Actions → New repository secret* and add `ANTHROPIC_API_KEY` (get a key at
   console.anthropic.com). Nothing else is needed: issues and commits use the built-in
   `GITHUB_TOKEN`.
3. **Enable Actions.** Open the *Actions* tab and enable workflows if GitHub asks.
   Under *Settings → Actions → General → Workflow permissions*, "Read and write
   permissions" is not required, because the workflow asks for `contents: write` and
   `issues: write` itself. If your organization caps the token at read-only, allow it there.
4. **Run it once by hand.** Go to *Actions → Weekly stock check → Run workflow*. You should
   get a new issue titled `Week of <date>: …`, and a commit that adds
   `history/results.csv` and `reports/<date>.md`.
5. **Make sure you get the email.** GitHub emails you about new issues on your own repo
   if you're watching it. Check *Watch → Participating and @mentions* or *All Activity*,
   and your notification settings at github.com/settings/notifications.

After that it runs automatically on Fridays at 22:00 UTC (5pm ET in winter, 6pm in summer).

> **Heads-up:** GitHub pauses scheduled workflows in repos with no activity for 60 days.
> The weekly history commit counts as activity and should prevent this. If it ever gets
> paused (for example after several failed runs in a row), re-enable it from the Actions tab.

## Editing positions

Edit the `tickers` list in `config.yaml`. The Claude model (`model`), the number of web
searches per ticker and the issue label are set there too.

## Running locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...        # optional; without it the news check is skipped
python src/main.py --dry-run        # prints the report; writes nothing, opens no issue
python src/main.py --dry-run --skip-news   # price rules only, no API cost
python -m pytest -q                 # unit tests (synthetic prices, no network)
```

A full run without `--dry-run` writes `history/results.csv` and `reports/YYYY-MM-DD.md`.
It opens an issue only when `GITHUB_REPOSITORY` and `GITHUB_TOKEN` are set, as they are in
Actions.

## Rules

| Rule | Meaning |
|---|---|
| A1 | Close below the 200-day SMA. `NEW` if it was above 5 trading days ago, else `ONGOING` |
| A2 | Death cross: the 50-day SMA crossed below the 200-day in the last 10 trading days (and is still below) |
| A3 | Watch only: below the 50-day SMA, still above the 200-day |
| B1 | Earnings miss (EPS or revenue) or lowered / below-consensus guidance |
| B2 | 2+ analyst downgrades, or 1 major-firm downgrade with a large price-target cut |
| B3 | Material negative news (regulatory/antitrust, major lawsuit, CEO/CFO exit, accounting issue, lost major customer, large dilutive offering, safety recall) |

| Status | Condition |
|---|---|
| SELL SIGNAL | (A1 or A2) and any B flag |
| REVIEW | (A1 or A2) alone, or any B flag alone |
| WATCH | A3 only |
| OK | no flags |

Failure handling:

- If a ticker's price data can't be fetched, it shows as `DATA UNAVAILABLE`. A news red flag
  still raises it to REVIEW.
- If Claude's reply isn't valid JSON, the call is retried once. After that the ticker is
  marked `NEWS CHECK FAILED` and treated as having no B flags.
- The run exits nonzero, and opens no issue, only when every ticker failed both checks.
- Streaks ("REVIEW for 3 weeks in a row", "newly flagged this week") come from
  `history/results.csv`. Re-running on the same day replaces that day's rows.

## Layout

```
config.yaml               tickers, model, settings
src/prices.py             data fetching (the one swap point) and moving averages
src/rules.py              A1–A3 and status logic
src/news.py               Claude API + web search, JSON validation
src/report.py             Markdown report and streaks
src/store.py              history CSV read/write
src/github_issue.py       open this week's issue, close last week's
src/main.py               orchestration
history/results.csv       week-to-week memory (committed by the workflow)
reports/                  one Markdown report per week
tests/                    unit tests
.github/workflows/weekly-check.yml
```

## Swapping the price source

yfinance is unofficial and breaks from time to time. To switch providers, rewrite
`fetch_closes()` in `src/prices.py` so it returns a pandas Series of daily closes, oldest
first. Nothing else needs to change.

---

These are rule-based flags for your own review, not financial advice.
