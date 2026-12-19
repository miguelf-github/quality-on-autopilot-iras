# Why these holdings

Written December 2026. The mix is the same for Roth and Traditional IRAs. These are the owner's decisions and reasons, not advice. [STRATEGY.md](STRATEGY.md) covers how the bot invests.

## The idea

- **Put each holding where its taxes hurt least.** REIT and BDC dividends are mostly taxed as ordinary income in a regular account. Inside an IRA they aren't taxed as they arrive.
- **Growth still matters.** Nothing is taxed while it stays in either kind of IRA. Qualified Roth withdrawals are tax-free; Traditional withdrawals are taxed as income. Index funds are most of the mix.
- **Rising income over high income.** With decades to go, a growing dividend can beat a bigger one that stands still.

## The funds

| Holding | Job | Why this one |
|---|---|---|
| **SPYM** (25%) | Core | The S&P 500 at one of the lowest fees available. |
| **SCHD** (20%) | Income and value | 100 US companies screened for dividend history and financial strength. |
| **QQQM** (10%) | Tech and growth tilt | The Nasdaq 100 at a lower fee than QQQ. It overlaps SPYM on purpose. |
| **VIG** (15%) | Dividend growth | Companies with at least 10 years of raises in a row, at a very low fee. Grows faster but yields less than SCHD. |
| **AVUV** (10%) | Small cap value | Captures the size and value factors of the Fama-French Three-Factor Model (see below). The other funds hold almost no small companies. |
| **ENFR** (5%) | Energy infrastructure | Pipelines and similar businesses. Holding partnerships (MLPs) through a fund avoids K-1 forms and the special tax (UBTI) they can cause in an IRA. |

## AVUV and the Three-Factor Model

Eugene Fama and Kenneth French found that three factors explain most of the difference in returns between diversified stock portfolios:

| Factor | Idea | Covered by |
|---|---|---|
| Market | Stocks have returned more than cash | Every fund here, mainly SPYM |
| Size | Small companies have returned more than large ones | AVUV |
| Value | Cheap companies have returned more than expensive ones | AVUV, and partly SCHD |

SPYM and QQQM are large companies and lean toward growth, so without AVUV the portfolio would have almost no size exposure and little value. AVUV also screens for profitability, a factor Fama and French added in their later five-factor model.

These are long-run averages, not promises. Small value has trailed large growth for a decade or more at a time, and at 10% of the portfolio this is a tilt, not a full factor strategy.

## The REITs and the BDC

One company per type, so no single kind of property or lender dominates.

| Holding | Type | Share of group | Why | Watch |
|---|---|---|---|---|
| **O** (Realty Income) | Net lease | 30% | Tenants pay most property costs; long dividend record | Slow growth, needs constant new deals |
| **MAIN** (Main Street Capital) | BDC | 25% | Runs itself instead of paying an outside manager | Loan losses in a recession; its price is often far above book value |
| **MAA** (Mid-America Apartments) | Apartments | 20% | Sun Belt housing, low debt | New supply holding down rents; cash flow per share was falling in late 2026 |
| **VICI** (VICI Properties) | Casinos and experiences | 15% | Very long leases on hard-to-replace properties | A few large tenants |
| **CUBE** (CubeSmart) | Self-storage | 10% | Low upkeep, quick to reprice | Slow growth lately, so it gets the smallest share |

### The alternatives

The default isn't always the best choice for someone starting later. [universe.json](../universe.json) holds every screened candidate with its source. Results for the third quarter of 2026, checked December 19, 2026:

| Type | Company | Growing | Dividend covered | Balance sheet |
|---|---|---|---|---|
| Net lease | **O** | Yes, +3.7% | Yes, 73% payout | Yes, 5.4x |
| | NNN | Yes, +5.8% | Yes, 68% payout | Yes, 5.6x |
| | ADC | Yes, +4.9% | Yes, 69% payout | Yes, 4.8x |
| | GTY | Yes, +3.2% | Yes, 78% payout | Yes, 5.2x |
| BDC | **MAIN** | Yes, +2.7% | Yes, 112% covered | Yes, 0.9% bad loans |
| | HTGC | Yes, +1.1% | Yes, 118% covered | Yes, 0.3% bad loans |
| | ARCC | **No**, -3.2% | **No**, 96% covered | Yes, 1.4% bad loans |
| Apartments | **MAA** | **No**, -1.1% | Yes, 82% payout | Yes, 4.7x |
| | VMRK | Yes, +5.1% | Yes, 68% payout | Not confirmed |
| Casinos | **VICI** | Yes, +4.3% | Yes, 74% payout | Yes, 4.8x |
| Storage | **CUBE** | Yes, +1.5% | Yes, 80% payout | Yes, about 4.8x |
| | PSA | Yes, +0.7% | Yes, 69% payout | Yes, 3.4x |

Bold names are the defaults. Payouts were calculated from each company's own figures, and companies define cash flow a little differently, so treat small gaps as ties.

- **NNN or O:** NNN grew faster with a lower payout in this quarter. O is much larger and more spread out. One quarter doesn't settle it.
- **ADC** has the lowest debt here, and about 65% of its rent comes from investment-grade tenants.
- **GTY** is concentrated in gas stations and convenience stores.
- **HTGC** lends to venture-backed technology and life science companies, so its risks differ from MAIN's.
- **VMRK** (Vivmark Residential) formed in August 2026 when Equity Residential (EQR) merged with AvalonBay. Its growth figure compares against AvalonBay alone, and it has little history as one company.

- **PSA or CUBE:** Public Storage is the largest self-storage company, with less debt and a lower payout. CUBE is the default because its dividend is higher and still rising, while PSA has paid the same $3.00 a quarter since 2023. Both are growing slowly: CUBE's cash flow per share for the first nine months of 2026 was slightly below 2025.

## Left out on purpose

| Left out | Why |
|---|---|
| Bonds | This is a long-term growth portfolio, for money that isn't needed soon. |
| International funds | Large US companies already sell worldwide. |
| REIT and BDC funds | They hold weaker names alongside the good ones; BDC funds also carry high total fees. |
| Low-yield REITs (PLD, EQIX, WELL, AMT) | Little income to shelter. PLD and EQIX are in the taxable version. |
| A second company of any type | One per type keeps the list short. The others are alternatives, not additions. |
| NLCP (NewLake) | Cannabis properties, and it trades over the counter, where the bot's price feed doesn't reach. |
| DGRO | Too similar to VIG. |
| Covered-call funds | They trade away growth for income now. |
| Individual MLPs | K-1 forms and possible tax inside the IRA. |

## What this gives up

- **No cushion.** It is all stocks. A severe crash could cut it in half.
- **One country,** and US stocks have trailed other markets for years at a time.
- **Less growth than a pure index mix** if big tech keeps leading.
- **Interest rates and credit.** The REITs suffer when rates rise, and BDCs often cut dividends in recessions.

These tradeoffs are known and accepted.
