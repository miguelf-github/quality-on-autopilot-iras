# Strategy

## Each run
1. **Cash:** takes all the cash, minus `cash_buffer`. It never borrows. `max_per_run` can limit each run; `null` means no limit.
2. **Valuation lean:** compares each holding with its own history: P/E below normal, or yield above normal, counts as cheap. Targets shift toward cheaper holdings by at most `max_tilt` (20%) before rescaling. Figures older than 45 days are ignored, and the lean needs at least two current figures. Set `max_tilt` to 0 to turn it off.
3. **Buy what's light:** splits the money among holdings below target, most to the furthest below.

## Rebalancing (optional)
Selling inside an IRA isn't taxed, so trimming is possible here. It is off unless you pass `--rebalance`. Then anything more than `rebalance_band` (25%) above its target is trimmed back to target, and the money goes to what's light. Example: a 20% target is trimmed once it passes 25%.

Once a year is plenty. In paper mode the sells go first; run again without `--rebalance` to buy once they fill.

## REITs and the BDC (single stocks)
An index replaces its losers; a single stock doesn't. So:
- The group shares one target (`stocks.target`), split by each stock's `share`. No stock's target can pass `max_each` (5%).
- A stock is bought only if you reviewed its latest quarterly report in the last 100 days and it passed all three checks.

| Check | REITs | BDC |
|---|---|---|
| Growing | Cash flow per share (FFO or AFFO) | Book value per share (NAV) steady or rising |
| Dividend covered | By that cash flow | Regular dividend, by net investment income |
| Balance sheet | Debt under control | Few bad loans, debt under control |

- If a stock isn't cleared, its share goes to the funds. The bot doesn't sell it; that is your decision.

## Dividends
**DRIP on (default):** dividends compound even if nobody runs the bot, but buy more of the holding that paid them, even when it is heavy, expensive or has failed a review. If a stock fails, turn off DRIP for it.

**DRIP off (power users):** dividends arrive as cash and follow the rules above. This portfolio pays more income than the taxable version, so steering matters more, but only if you run the bot regularly.

The setting can't change your broker, so match it there. Reinvested dividends are not contributions.

## Limits
- Percentages cover only the holdings in your config. Everything else in the account is ignored.
- The contribution tracker knows only what you type in.
- A fund's listed P/E differs between websites. Use the same source and kind for both numbers.
- It doesn't handle withdrawals, conversions or required minimum distributions.
