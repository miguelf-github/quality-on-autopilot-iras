# Quality on Autopilot: IRAs

**Income that belongs in a tax shelter, and growth that never gets taxed along the way.** You contribute; the bot plans purchases of low-cost index funds, four REITs and a business lender (BDC), sending most of the money to whatever is furthest below target and leaning toward what is cheap against its own history.

The IRA companion to [Quality on Autopilot](https://github.com/miguelf-github/quality-on-autopilot), which is built for regular taxable accounts.

It aims for long-term growth with rising income, not guaranteed market-beating returns. Expect it to lag when big tech leads, and to fall with the market in a crash: it holds no bonds.

## Two ways to use it

| | Paper mode | Ticket mode |
|---|---|---|
| Money | Practice (Alpaca paper account) | Your real IRA, at any broker |
| Who places orders | The bot, when you run `--execute` | You, from `data/orders/<account>_ticket_<date>.csv` |
| Holdings come from | The paper account | `data/<account>_holdings.csv`, updated before each run |
| Dividends | Not simulated, so paper results run a little low | Real; DRIP on by default, or off to let the bot redeploy them |
| Set in `.env` | `MODE=paper` | `MODE=ticket` |

**It can't place orders in a real IRA.** Alpaca doesn't offer IRAs to individuals, so the bot has no real-money mode at all.

## What it buys

| Holding | Role | Default target |
|---|---|---|
| SPYM | S&P 500 | 25% |
| SCHD | Top 100 US dividend stocks | 20% |
| VIG | Companies that raise dividends every year | 15% |
| QQQM | Nasdaq 100 | 10% |
| AVUV | US small cap value, for the Fama-French size and value factors | 10% |
| ENFR | Energy infrastructure | 5% |
| O, MAIN, MAA, VICI, CUBE | Four REITs and a BDC, one per type | 15% together |

The mix is the same for a Roth or a Traditional IRA, and you can change the weights during setup. The defaults are one person's choice, not a recommendation. **The REITs and BDC are swappable.** [universe.json](universe.json) lists screened candidates for each type, such as NNN instead of O, or Public Storage instead of CUBE. The defaults are what the owner chose to buy; yours can differ. Choose with `uv run setup_wizard.py --step picks`.

[Why these holdings](docs/WHY_THESE_HOLDINGS.md) explains each pick and what was left out on purpose.

## Quick start

1. Install [uv](https://docs.astral.sh/uv/). There is nothing else to install.
2. Create a free [Alpaca](https://alpaca.markets/) account. You'll use its paper trading keys, for practice orders and for prices.
3. Get the code. With git:

```bash
git clone https://github.com/miguelf-github/quality-on-autopilot-iras.git
cd quality-on-autopilot-iras
```

   Or choose **Code > Download ZIP** on GitHub, unzip it, and open a terminal in that folder.

4. Run the guided setup. It never places an order, and you can run it again at any time:

```bash
uv run setup_wizard.py
```

## Use

```bash
uv run bot.py                          # the plan (ticket mode also writes the ticket)
uv run bot.py --simulate 500           # plan a pretend $500 contribution
uv run bot.py --execute                # paper mode: place the practice orders
uv run bot.py --rebalance              # also trim what has grown far above target
uv run bot.py --account traditional    # use the other IRA
uv run setup_wizard.py --check         # what needs attention
```

Each run plans to invest all the cash except a small buffer. A new Alpaca paper account starts with a large practice balance, and the first `--execute` invests it. To use smaller amounts, set a limit with `uv run setup_wizard.py --step amount`.

Keep it current with `uv run setup_wizard.py --step ...`: `contributions` whenever you contribute, `wash_sales` after a loss sale in a taxable account, `valuations` monthly, `picks` and `reviews` each quarter. See [docs/SCHEDULE.md](docs/SCHEDULE.md).

## IRA rules to know

- **Contribution limit:** $7,500 for 2026 and 2027, or $8,600 if you're 50 or older, across all your IRAs together ([IRS, November 2026](https://www.irs.gov/newsroom/401k-limit-increases-to-25500-for-2027-ira-limit-remains-7500)). The limit can change each year, so confirm it at irs.gov. When a new year starts, `--step contributions` adds it with last year's limit for you to check. The bot shows what's left from the numbers you enter. It can't see your accounts or check your eligibility.
- **Roth income limit:** above a certain income you can contribute less, or nothing, to a Roth. Check [irs.gov](https://www.irs.gov/retirement-plans/roth-iras).
- **Wash sales:** if you sell something at a loss in a taxable account and buy it in an IRA within 30 days before or after, including through DRIP, you can lose that tax loss for good. List those sales, or planned ones, with `uv run setup_wizard.py --step wash_sales` and the bot won't buy those holdings in that window. It can't see your other accounts or switch off DRIP, so do that yourself.

The full rules are in [docs/STRATEGY.md](docs/STRATEGY.md). AI agents should follow [AGENTS.md](AGENTS.md).

## Tests

```bash
uv run tests/test_rules.py
```

## Disclaimer

Not investment or tax advice. You are responsible for every order placed with this software. Every holding is a stock fund or a stock, and any of them can lose half its value or more.
