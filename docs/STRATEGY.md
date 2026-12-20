# Strategy

## Each run
1. **Cash:** takes all the cash, minus `cash_buffer`. It never borrows. `max_per_run` can limit each run; `null` means no limit.
2. **Valuation lean:** compares each holding with its own history: P/E below normal, or yield above normal, counts as cheap. Targets shift toward cheaper holdings by at most `max_tilt` (20%) before rescaling. Figures older than 45 days are ignored, and the lean needs at least two current figures. Set `max_tilt` to 0 to turn it off.
3. **Buy what's light:** splits the money among holdings below target, most to the furthest below. A holding in a wash sale window (below) keeps its target but gets nothing this run.

## Rebalancing (optional)
Selling inside an IRA isn't taxed, so trimming is possible here. It is off unless you pass `--rebalance`. Then anything more than `rebalance_band` (25%) above its target is trimmed back to target, and the money goes to what's light. Example: a 20% target is trimmed once it passes 25%.

Once a year is plenty. In paper mode the sells go first; run again without `--rebalance` to buy once they fill.

## REITs and the BDC (single stocks)
An index replaces its losers; a single stock doesn't. So:
- The group shares one target (`stocks.target`), split by each stock's `share`. No stock's target can pass `max_each` (5%).
- A stock is bought only if you reviewed its latest quarterly report in the last 130 days (`review_max_age_days`) and it passed all three checks. The longest gap between reports runs from the third-quarter report (late October or early November) to the year-end report (late February), about 115 to 125 days, so 130 leaves time to review the new one without blocking every stock each winter.

| Check | REITs | BDC |
|---|---|---|
| Growing | Cash flow per share (FFO or AFFO) | Book value per share (NAV) steady or rising |
| Dividend covered | By that cash flow | Regular dividend, by net investment income |
| Balance sheet | Debt under control | Few bad loans, debt under control |

- **Candidates:** [universe.json](../universe.json) lists screened companies for each type, with the facts, the result and the filing. Screening uses the same three checks, with these lines:

| Check | Passes when |
|---|---|
| Growing | REIT: quarterly cash flow per share is up from a year ago. BDC: book value per share is up since the last year-end |
| Dividend covered | REIT: the dividend is under 90% of cash flow per share. BDC: net investment income at least covers the regular dividend |
| Balance sheet | REIT: net debt under 6x EBITDA. BDC: bad loans under 2% of the portfolio at fair value |

- **The screen is a snapshot, not permission to buy.** It goes out of date every quarter, and your pick still needs your own review.
- **Swapping:** choose another company of the same type with `--step picks`. The bot never sells the old one for you. It counts toward the new pick's target, so you don't end up with two full positions.
- If a stock isn't cleared, its share goes to the funds. The bot doesn't sell it; that is your decision. If it failed, the bot names the alternatives of the same type that passed the screen.

## Wash sales
If you sell something at a loss in a taxable account and buy it in any account within 30 days before or after the sale, the loss can be lost for good. Buying in an IRA counts, and so does a reinvested dividend.

- List each loss sale with `uv run setup_wizard.py --step wash_sales`: the holding and the date. For a sale you're planning, enter its future date, which protects the 30 days before it.
- If what you sold tracks the same index as a holding here (VOO and SPYM, say), list that holding too. The IRS doesn't define "substantially identical", so this is the safe side.
- The bot won't buy a listed holding from 30 days before the sale through 30 days after. Its target stays, and the money goes to the other holdings this run. Selling inside the IRA is unaffected.
- The step drops entries once their window ends. `--check` lists the windows still open.
- Turn off DRIP for those holdings yourself, here and in the taxable account, until the window ends.

## Dividends
**DRIP on (default):** dividends compound even if nobody runs the bot, but buy more of the holding that paid them, even when it is heavy, expensive or has failed a review. If a stock fails, turn off DRIP for it.

**DRIP off (power users):** dividends arrive as cash and follow the rules above. This portfolio pays more income than the taxable version, so steering matters more, but only if you run the bot regularly.

The setting can't change your broker, so match it there. Reinvested dividends are not contributions.

## Limits
- Percentages cover only the holdings in your config. Everything else in the account is ignored, including a stock that failed its review. Each run says how much that is.
- The contribution tracker and the wash sale check know only what you type in.
- A fund's P/E differs a lot between sources. In late November 2026 the Nasdaq 100's forward P/E was listed anywhere from 16.75 to 19.97. Use one source and one kind for **every** fund, not just for both numbers of one fund. The bot warns you if the P/E sources don't match. The example config has no valuations, so the lean stays off until you enter your own.
- It doesn't handle withdrawals, conversions or required minimum distributions.
