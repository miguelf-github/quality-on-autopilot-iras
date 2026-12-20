# How often to run it

| When | What |
|---|---|
| Each contribution | `uv run setup_wizard.py --step contributions`, then `uv run bot.py`. In a new year it adds that year; check the limit at irs.gov |
| After a loss sale in a taxable account, or before a planned one | `uv run setup_wizard.py --step wash_sales` |
| Monthly | `uv run setup_wizard.py --step valuations` |
| After quarterly reports | `uv run setup_wizard.py --step reviews`, and `--step picks` if one fails |
| Once a year | `uv run bot.py --rebalance`, if you want to trim |

**Ticket mode:** update `data/<account>_holdings.csv` first (it must be less than 24 hours old), then place the ticket at your broker. Finish any sells before the buys.

**Paper mode** can run by itself during US market hours (9:30-16:00 New York time). `--execute` places practice orders without asking. Windows example, Mondays at 10:33 local time:

```bat
schtasks /Create /TN "Quality on Autopilot IRAs" /SC WEEKLY /D MON /ST 10:33 /TR "cmd /c cd /d C:\path\to\quality-on-autopilot-iras && uv run bot.py --execute"
```

Each run is saved in `data/reports/`. Read the reports, because a stopped run doesn't alert you.
