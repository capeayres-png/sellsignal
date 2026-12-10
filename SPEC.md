# Spec: Weekly Stock Sell-Signal Agent

Paste this into Claude Code (or commit it to the repo as `SPEC.md` and ask Claude Code to build it).

## Goal

Build a small Python project that runs once a week on GitHub Actions. It checks my stock positions against a set of sell-signal rules and sends me a report. It only flags positions for my own review. It never trades and never says "sell."

Split of work:
- **Code handles the numbers.** It pulls real price history and calculates moving averages and trend breaks itself, without asking an LLM.
- **Claude handles the judgment.** The Claude API with web search reads the past week's news for each ticker and classifies any red flags.

## Positions

Store the tickers in `config.yaml` so I can edit them without touching code:

```yaml
tickers: [AAPL, AMAT, AMD, AMZN, AXP, COST, DKNG, GOOG, LLY, MSFT, NOC, NVDA, ORCL]
```

## Part 1: Price data and trend rules (pure Python)

- Use `yfinance` to fetch about 1 year of daily closes for each ticker. Put the data fetching behind one small function so the source is easy to swap later, since yfinance is unofficial and sometimes breaks.
- For each ticker, calculate:
  - The latest close and the % change over the week
  - The 50-day and 200-day simple moving averages (SMA)
  - Whether the close was above or below the 200-day SMA 5 trading days ago
- Rules:
  - **A1:** The close is below the 200-day SMA. Mark it `NEW` if it was above 5 trading days ago, otherwise `ONGOING`.
  - **A2:** Death cross. The 50-day SMA crossed below the 200-day SMA within the last 10 trading days.
  - **A3 (watch only):** The close is below the 50-day SMA but still above the 200-day.
- If data is missing for a ticker, mark that ticker `DATA UNAVAILABLE` and keep going. Never crash the whole run.

## Part 2: News red flags (Claude API with web search)

- Use the Anthropic Python SDK with the server-side **web search tool**. Check the current docs for the exact tool name and version.
- Model: a current Sonnet model, set in `config.yaml`.
- Make one call per ticker and ask for news from the **past 7 days only**. Have the model return **strict JSON**:

```json
{
  "ticker": "NVDA",
  "b1_earnings_miss_or_guidance_cut": false,
  "b2_downgrades": false,
  "b3_material_negative_news": false,
  "summary": "one sentence",
  "sources": ["https://..."]
}
```

- Rule definitions to include in the prompt:
  - **B1:** An earnings report with an EPS or revenue miss vs. consensus, or lowered or below-consensus guidance.
  - **B2:** Two or more analyst downgrades, or one downgrade from a major firm with a large price-target cut.
  - **B3:** Material negative news, meaning any of these:
    - A regulatory or antitrust action
    - A significant lawsuit or ruling
    - A CEO or CFO departure
    - An accounting problem or restatement
    - Loss of a major customer or contract
    - A large dilutive offering
    - A product safety recall
- Tell the model to set a flag only if a source dated within the window supports it, and to leave it `false` when unsure.
- Validate the JSON. On a parse error, retry once, then mark that ticker `NEWS CHECK FAILED`.

## Part 3: Status per ticker

| Status | Condition |
|---|---|
| SELL SIGNAL | (A1 or A2) **and** any B flag |
| REVIEW | (A1 or A2) alone, **or** any B flag alone |
| WATCH | A3 only |
| OK | no flags |

## Part 4: History (week-to-week memory)

- Append each run's results to `history/results.csv`, one row per ticker per week: date, ticker, close, week %, SMA50, SMA200, each rule flag, status.
- Use the history in the report to call out **streaks**, e.g. "REVIEW for 3 weeks in a row" or "newly flagged this week."
- The workflow commits the updated history back to the repo.

## Part 5: Report and delivery

- Write the report in Markdown, in this order:
  1. A headline: `Week of <date>: X sell signals, Y to review, Z on watch`
  2. SELL SIGNAL and REVIEW tickers first. For each one: which rules fired, the price vs. its 50-day and 200-day SMAs, the news summary, source links, and any streak.
  3. A table of all tickers: ticker | close | week % | vs 50-day | vs 200-day | status
  4. Tickers with unavailable data or failed checks
  5. A closing line: "These are rule-based flags for your own review, not financial advice."
- **Delivery:** open a new **GitHub Issue** each week, titled with the headline, with the report as the body. GitHub emails me about new issues on my own repo, so no email setup is needed. Close the previous week's issue.
- Also save the report to `reports/YYYY-MM-DD.md`.

## Part 6: GitHub Actions

- Workflow file: `.github/workflows/weekly-check.yml`
- Schedule: Fridays at `0 22 * * 5` (UTC). That's 5pm ET in winter and 6pm in summer, after the market close either way.
- Also add `workflow_dispatch` so I can run it manually from the Actions tab.
- Secrets: `ANTHROPIC_API_KEY`. Use the built-in `GITHUB_TOKEN` for creating issues and committing, with `contents: write` and `issues: write` permissions.
- Note: GitHub can pause scheduled workflows in repos with no activity for 60 days. The weekly history commit should prevent that, but mention it in the README.

## Project layout

```
config.yaml
src/prices.py      # data fetching and moving averages
src/rules.py       # A1–A3 and status logic
src/news.py        # Claude API calls and JSON validation
src/report.py      # Markdown report and streaks
src/main.py        # orchestrates; exits nonzero only if every ticker failed
history/results.csv
reports/
tests/             # unit tests for rules.py using synthetic price series
README.md          # setup steps: add the secret, enable Actions, run manually once
```

## Done when

- `python src/main.py --dry-run` runs locally and prints the report without creating an issue or committing.
- Unit tests cover A1 (NEW vs. ONGOING), A2, A3, and every status combination.
- A manual `workflow_dispatch` run on GitHub creates an issue and commits the history.
