# Quarterly mutual fund holdings tracker for China A shares

[中文](README.md) · [Historical verification](examples/sample_out/report.md) · [Evidence](EVIDENCE_INDEX.md) · Community project v1.1.0 for QuantSkills task TS202612070DFBE2. Research only. No broker connection or investment advice.

Load the complete directory as a local QuantStudio Skill. Use a writable Python 3.12 environment with requirements.txt installed. Configure domestic PandaData credentials outside the workspace and the form. Choose a daily review or verification through 2026-12-29. From the parent directory, run the following with that environment active.

```bash
python -B skill-fund-quarterly-tracker/scripts/run.py --mode daily --as-of 2026-10-24 --cache fund_cache --out plan
python -B skill-fund-quarterly-tracker/scripts/run.py --mode verify --as-of 2026-12-29 --cache fund_cache --out audit
python -B skill-fund-quarterly-tracker/scripts/check.py --out audit --cache fund_cache
```

Read report.html for the next opening session and the status of each candidate. The two pool files contain all first triggers. A new top-ten position may have been held at a lower weight before. A reduction requires both a smaller share count and a lower portfolio weight. Ambiguous sales dates are confined to a separate audit.

The fixed comparison uses the first ten signals per book per quarter, twenty independently funded slots, next-open entries and 10, 20 and 60 open-to-open intervals. The primary 20-session test compares net returns with unfiltered entries and matching CSI 300 and CSI 500 price indices. Costs are 10 bp on entry and 15 bp on exit. Ten quarters are held out chronologically. The latest incomplete window stays separate. The all-event averages are diagnostic only. No horizon met the adoption criteria.

Source revisions, publication latency, share-class matching, daily-bar execution assumptions, thin samples and trading capacity limit interpretation. Keep licensed data caches and credentials private. See [freeze](references/freeze.md), [fields](references/data.md) and [license](LICENSE).

## New questions after the main test

The 20-session portfolio returned −10.74% after fees against +6.89% for the otherwise identical unfiltered baseline. None of the 100 selected entries was vetoed in time. A subsequent exit-on-warning comparison reduced drawdown from 29.78% to 26.91% and reduced net return to −11.73%.

Daily output now shows trailing 250-session appreciation, change since quarter-end and the previous quarter's share of eligible fund portfolios holding the stock in their top ten. A share of at least 1% defines broad ownership. The holding snapshots cannot reveal entry costs or trade dates.

Verification adds [event comparisons](references/extension.md) and [portfolio scenarios](references/decision.md). Among 3,020 events, broad ownership lagged narrow ownership by 1.71 percentage points in 20-session excess versus the CSI 500. Waiting five or ten sessions lowered raw average returns, yet the benchmark-adjusted effect changed sign across indices. Prior doublers had a 17.10 point lead over other stocks on the same excess measure over 250 sessions. Removing 2024Q3 reversed this to a 7.30 point deficit. Only one complete subsequent calendar year was available. Four long-horizon and two calendar-year exits remained unresolved and were excluded from means. None of these exploratory results overrides the frozen test.
