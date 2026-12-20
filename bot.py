# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Quality on Autopilot for IRAs. Standard library only.

  uv run bot.py                        show the plan (ticket mode also writes an order ticket)
  uv run bot.py --account traditional  use the other IRA (default: ACCOUNT in .env)
  uv run bot.py --simulate 500         show the plan for a pretend $500 contribution
  uv run bot.py --rebalance            also trim holdings far above target
  uv run bot.py --execute              paper mode: place practice orders

It only ever places orders in an Alpaca PAPER account. For a real IRA it writes a
ticket that you place at your broker.
"""
import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
PAPER_URL = "https://paper-api.alpaca.markets"  # there is deliberately no live URL
DATA_URL = "https://data.alpaca.markets"
MIN_ORDER = 1.0  # Alpaca's minimum dollar amount for a fractional order
FULL_TILT_GAP = 0.20
MAX_HOLDINGS_AGE_HOURS = 24
REVIEW_CHECKS = ("growing", "dividend_covered", "balance_sheet_ok")
WASH_SALE_DAYS = 30
ACCOUNTS = ("roth", "traditional")

ENV_KEYS = ("ACCOUNT", "MODE", "ALPACA_API_KEY", "ALPACA_SECRET_KEY")


class BotError(Exception):
    """A condition under which the bot must not trade."""


def load_env(path=None):
    """Read KEY=value lines from .env. Real environment variables win,
    including settings that .env leaves out."""
    path = path or ROOT / ".env"
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, eq, value = line.partition("=")
            if eq and not name.lstrip().startswith("#"):
                values[name.strip()] = value.strip().strip("\"'")
    return {**values, **{k: v for k, v in os.environ.items() if k in values or k in ENV_KEYS}}


def pick_account(env, choice=None):
    account = (choice or env.get("ACCOUNT") or "roth").lower()
    if account not in ACCOUNTS:
        raise BotError(f"ACCOUNT must be roth or traditional, not {account}")
    return account


def config_path(account):
    return ROOT / f"config.{account}.json"


def load_config(account):
    path = config_path(account)
    if not path.exists():
        raise BotError(f"{path.name} not found; run: uv run setup_wizard.py --account {account}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_universe():
    return json.loads((ROOT / "universe.json").read_text(encoding="utf-8"))


# ---------- pure logic ----------

def base_weights(cfg):
    """Weights for funds, and for each stock's share of the group. null = not bought yet."""
    funds = {s: w for s, w in cfg["targets"].items() if w is not None}
    group = cfg["stocks"]
    stocks = {}
    if group["target"] is not None:
        stocks = {s: group["target"] * v["share"] for s, v in group["list"].items()}
    return funds, stocks


def validate(cfg):
    funds, stocks = base_weights(cfg)
    weights = {**funds, **stocks}
    if not funds:
        raise BotError("no weights set yet")
    if any(w <= 0 for w in weights.values()):
        raise BotError("every weight must be above 0 (or null)")
    if len(weights) != len(funds) + len(stocks):
        raise BotError("a stock is also listed under targets")
    if stocks and abs(sum(v["share"] for v in cfg["stocks"]["list"].values()) - 1) > 1e-6:
        raise BotError("the shares inside the stock group don't add up to 100%")
    if abs(sum(weights.values()) - 1) > 1e-6:
        raise BotError(f"target weights add up to {100 * sum(weights.values()):.2f}%, not 100%")
    if any(w > cfg["stocks"]["max_each"] + 1e-9 for w in stocks.values()):
        raise BotError(f"the stock group's target gives one stock more than {100 * cfg['stocks']['max_each']:g}%")
    if not 0 <= cfg["max_tilt"] <= 0.5:
        raise BotError("max_tilt must be between 0 and 0.5")
    if cfg["rebalance_band"] <= 0:
        raise BotError("rebalance_band must be above 0")
    cap = cfg["max_per_run"]
    if (cap is not None and cap <= 0) or cfg["cash_buffer"] < 0:
        raise BotError("max_per_run must be positive or null, and cash_buffer not negative")
    for sale in cfg.get("wash_sales", []):
        if not str(sale.get("symbol") or "").strip():
            raise BotError("every wash_sales entry needs a symbol")
        try:
            date.fromisoformat(sale["sold"])
        except (KeyError, TypeError, ValueError):
            raise BotError(f"wash_sales: {sale.get('symbol')} needs a sold date like 2026-12-01")


def review_problem(review, max_age_days, today):
    """Why a single stock may not be bought, or None if its review is current and passes."""
    if not review["reviewed"]:
        return "not reviewed yet"
    age = (today - date.fromisoformat(review["reviewed"])).days
    if age < 0:
        return "review date is in the future"
    if age > max_age_days:
        return f"review is {age} days old"
    failed = [c for c in REVIEW_CHECKS if review[c] is not True]
    return "failed " + ", ".join(failed) if failed else None


def wash_sale_blocks(sales, symbols, today):
    """Symbols that can't be bought today because of a loss sale in a taxable account.

    Buying within 30 days before or after that sale, in any account and including
    through DRIP, can cancel the tax loss. A planned sale can be entered with a future
    date, which protects the 30 days before it. Returns {symbol: last blocked day}.
    """
    blocks = {}
    for sale in sales:
        s = sale["symbol"].strip().upper()
        sold = date.fromisoformat(sale["sold"])
        if s in symbols and abs((today - sold).days) <= WASH_SALE_DAYS:
            until = sold + timedelta(days=WASH_SALE_DAYS)
            blocks[s] = max(until, blocks.get(s, until))
    return blocks


def tax_years(today):
    """Years you can still contribute for: last year's counts until the April 15 deadline."""
    return [today.year] if (today.month, today.day) > (4, 15) else [today.year - 1, today.year]


def same_type(universe, kind_of_business, symbol):
    """The other screened candidates for a stock's type, in listed order."""
    candidates = universe["types"].get(kind_of_business, {"candidates": {}})["candidates"]
    return {s: c for s, c in candidates.items() if s != symbol}


def passed_screen(candidate):
    return all(candidate[c] is True for c in REVIEW_CHECKS)


def fill_from_funds(funds, stocks):
    """Scale the funds so that, with the stocks as given, everything adds up to 1."""
    scale = (1 - sum(stocks.values())) / sum(funds.values())
    return {**{s: w * scale for s, w in funds.items()}, **stocks}


def cheapness(valuations, symbols, max_age_days, today):
    """Discount of each P/E (or yield) to its own normal level (0.10 = 10% cheaper).

    Compared with its own history because small value always has a lower P/E than
    the Nasdaq. Funds with missing or old figures are left out, with a reason.
    """
    cheap, skipped = {}, {}
    for s in symbols:
        v = valuations.get(s)
        if not v:
            skipped[s] = "no valuation entered"
            continue
        age = (today - date.fromisoformat(v["as_of"])).days
        # A high yield means a low price, so yield is compared the other way up.
        now, normal = ((v["pe"], v["normal_pe"]) if "pe" in v
                       else (v["normal_yield"], v["yield"]))
        if now <= 0 or normal <= 0:
            raise BotError(f"{s}: valuation figures must be above 0")
        if age < 0:
            raise BotError(f"{s}: valuation date {v['as_of']} is in the future")
        if age > max_age_days:
            skipped[s] = f"valuation is {age} days old"
        else:
            cheap[s] = 1 - now / normal
    return cheap, skipped


def mixed_sources(valuations, cheap):
    """True if the P/E figures in use don't all name the same source."""
    sources = {(valuations[s].get("source") or "not named").strip().lower()
               for s in cheap if "pe" in valuations[s]}
    return len(sources) > 1


def tilted_targets(targets, cheap, max_tilt):
    """Nudge targets toward cheaper funds, by at most max_tilt before rescaling.

    A fund 20 points cheaper than the average gets the full nudge. Funds without
    a valuation get none; with fewer than two there is nothing to compare.
    """
    if len(cheap) < 2:
        return dict(targets)
    avg = sum(cheap.values()) / len(cheap)
    raw = {s: w * (1 + max_tilt * max(-1, min(1, (cheap.get(s, avg) - avg) / FULL_TILT_GAP)))
           for s, w in targets.items()}
    total = sum(raw.values())
    return {s: w / total for s, w in raw.items()}


def allocate(amount, holdings, targets, skip=()):
    """Split amount across funds in proportion to how far each is below target.

    Symbols in `skip` keep their target and holdings but get no money this run.
    """
    if amount < MIN_ORDER:
        return {}
    total = amount + sum(holdings.get(s, 0) for s in targets)
    gaps = {s: max(0.0, w * total - holdings.get(s, 0)) for s, w in targets.items() if s not in skip}
    if not gaps:
        return {}
    if not sum(gaps.values()):  # everything buyable is at or above target
        gaps = {s: targets[s] for s in gaps}
    while gaps:
        gap_sum = sum(gaps.values())
        orders = {s: amount * g / gap_sum for s, g in gaps.items()}
        # Drop the smallest order if it is too small, and respread its money.
        smallest = min(orders, key=orders.get)
        if orders[smallest] >= MIN_ORDER or len(orders) == 1:
            break
        del gaps[smallest]
    cents = Decimal("0.01")
    rounded = {s: float(Decimal(str(v)).quantize(cents, ROUND_DOWN))
               for s, v in orders.items()}
    return {s: v for s, v in rounded.items() if v >= MIN_ORDER}


def trims(amount, holdings, targets, band):
    """Dollars to sell from holdings more than `band` above target, back down to target."""
    total = amount + sum(holdings.get(s, 0) for s in targets)
    sells = {}
    for s, w in targets.items():
        over = holdings.get(s, 0) - w * total
        if over > w * total * band and over >= MIN_ORDER:
            sells[s] = float(Decimal(str(over)).quantize(Decimal("0.01"), ROUND_DOWN))
    return sells


def contribution_lines(cfg, today):
    """What's left of the IRS limit. Last year's counts until the April 15 deadline."""
    lines = []
    for year in tax_years(today):
        c = cfg["contributions"].get(str(year))
        if not c or c["made"] is None:
            lines.append(f"{year} contributions: not entered (setup_wizard.py --step contributions)")
            continue
        left = c["limit"] - c["made"]
        lines.append(f"{year} contributions: ${c['made']:,.0f} of ${c['limit']:,.0f}, " + (
            f"${left:,.0f} left across all your IRAs" if left >= 0 else
            f"${-left:,.0f} OVER the limit. Fix this with your broker before the tax deadline"))
    return lines


def investable(cash, cfg):
    """Cash only: never borrows, keeps the buffer, obeys the optional limit."""
    spare = max(0.0, cash - cfg["cash_buffer"])
    return spare if cfg["max_per_run"] is None else min(spare, cfg["max_per_run"])


# ---------- Alpaca ----------

class Alpaca:
    def __init__(self, env):
        key, secret = env.get("ALPACA_API_KEY"), env.get("ALPACA_SECRET_KEY")
        if not key or not secret:
            raise BotError("ALPACA_API_KEY and ALPACA_SECRET_KEY are not set in .env")
        self.base = PAPER_URL
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
                        "Content-Type": "application/json"}

    def call(self, path, body=None, base=None, **params):
        url = (base or self.base) + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url, headers=self.headers, data=json.dumps(body).encode() if body else None)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            raise BotError(f"Alpaca {e.code} on {path}: {e.read().decode(errors='replace')}")
        except OSError as e:
            # Never retried: an order may have gone through before the failure.
            raise BotError(f"network problem on {path}: {e}")

    def prices(self, symbols):
        trades = self.call("/v2/stocks/trades/latest", base=DATA_URL,
                           symbols=",".join(symbols), feed="iex")["trades"]
        missing = [s for s in symbols if s not in trades]
        if missing:
            raise BotError(f"no price for {', '.join(missing)}")
        return {s: float(trades[s]["p"]) for s in symbols}

    def snapshot(self, symbols):
        account = self.call("/v2/account")
        if account.get("trading_blocked") or account.get("account_blocked"):
            raise BotError("Alpaca reports this account is blocked from trading")
        return {"cash": min(float(account["cash"]), float(account["buying_power"])),
                "holdings": {p["symbol"]: float(p["market_value"])
                             for p in self.call("/v2/positions")}}


# ---------- Real IRA at any broker (order ticket only) ----------

class HoldingsFile:
    """Plans from data/<account>_holdings.csv. Prices come from Alpaca's free data."""

    def __init__(self, path, alpaca, now=None):
        self.path, self.alpaca = path, alpaca
        self.now = now or datetime.now(timezone.utc)

    def snapshot(self, symbols):
        if not self.path.exists():
            raise BotError(f"{self.path.name} not found; run: uv run setup_wizard.py")
        saved = datetime.fromtimestamp(self.path.stat().st_mtime, timezone.utc)
        hours = (self.now - saved).total_seconds() / 3600
        if hours > MAX_HOLDINGS_AGE_HOURS:
            raise BotError(f"{self.path.name} was last saved {hours:.0f} hours ago; update it first")
        quantity = {}
        with self.path.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                s = row["symbol"].strip().upper()
                if s in quantity:
                    raise BotError(f"{s} is listed twice in {self.path.name}")
                quantity[s] = float(row["quantity"])
        if "CASH" not in quantity:
            raise BotError(f"{self.path.name} needs a CASH row")
        held = [s for s in symbols if quantity.get(s)]
        prices = self.alpaca.prices(held) if held else {}
        # Holdings outside the plan are only reported, so a missing price can't stop the run.
        unpriced = []
        for s in quantity:
            if quantity[s] and s != "CASH" and s not in symbols:
                try:
                    prices.update(self.alpaca.prices([s]))
                except BotError:
                    unpriced.append(s)
        return {"cash": quantity["CASH"], "holdings": {s: quantity[s] * p for s, p in prices.items()},
                "unpriced": unpriced}


def ignored_line(holdings, counted, unpriced=()):
    """One line on what NOW% leaves out, or None if it covers everything."""
    outside = {s: v for s, v in holdings.items() if s not in counted and v}
    if not outside and not unpriced:
        return None
    largest = sorted(outside, key=outside.get, reverse=True)
    names = [f"{s} ${outside[s]:,.2f}" for s in largest[:5]] + [f"{s} (no price)" for s in unpriced]
    more = f", and {len(largest) - 5} more" if len(largest) > 5 else ""
    return (f"Ignoring ${sum(outside.values()):,.2f} outside this plan, which NOW% leaves out: "
            f"{', '.join(names)}{more}")


def write_ticket(account, sells, buys):
    path = DATA / "orders" / f"{account}_ticket_{date.today().isoformat()}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["step", "side", "symbol", "dollars"])
        w.writerows([1, "sell", s, f"{v:.2f}"] for s, v in sells.items())
        w.writerows([2 if sells else 1, "buy", s, f"{v:.2f}"] for s, v in buys.items())
    return path


# ---------- run ----------

def run(cfg, api, execute, simulate=None, out=print, rebalance=False):
    validate(cfg)
    if execute and isinstance(api, HoldingsFile):
        raise BotError("ticket mode never places orders")
    today = datetime.now(timezone.utc).date()
    account, group = cfg["account"], cfg["stocks"]
    funds, stocks = base_weights(cfg)
    blocked = {}
    for s in stocks:
        why = review_problem(group["list"][s], group["review_max_age_days"], today)
        if why:
            blocked[s] = why
    # A blocked stock's share goes to the funds, never to the other stocks.
    stocks = {s: w for s, w in stocks.items() if s not in blocked}
    weights = fill_from_funds(funds, stocks)
    symbols = list(weights)
    # Swapped picks: what you still hold of the same type fills the new pick's slot,
    # so changing O to NNN doesn't end up owning two full positions.
    universe = load_universe()
    others = {s: [o for o in same_type(universe, group["list"][s]["type"], s) if o not in weights]
              for s in stocks}
    snap = api.snapshot(symbols + [o for group_others in others.values() for o in group_others])
    owned = {s: v for s, v in snap["holdings"].items() if s in weights}
    stand_ins = {s: {o: snap["holdings"][o] for o in others[s] if snap["holdings"].get(o)} for s in stocks}
    holdings = dict(owned)
    for s, held_others in stand_ins.items():
        if held_others:
            holdings[s] = owned.get(s, 0) + sum(held_others.values())
    amount = simulate if simulate is not None else investable(snap["cash"], cfg)
    cheap, skipped = cheapness(cfg["valuations"], symbols, cfg["valuation_max_age_days"], today)
    tilted = tilted_targets(weights, cheap, cfg["max_tilt"])
    tilted = fill_from_funds({s: tilted[s] for s in funds},
                             {s: min(tilted[s], group["max_each"]) for s in stocks})
    sells = trims(amount, holdings, tilted, cfg["rebalance_band"]) if rebalance else {}
    # Never sell more of a pick than is owned; stand-ins are left for the user to decide.
    sells = {s: min(v, round(owned.get(s, 0), 2)) for s, v in sells.items()
             if min(v, owned.get(s, 0)) >= MIN_ORDER}
    after = {s: v - sells.get(s, 0) for s, v in holdings.items()}
    wash = wash_sale_blocks(cfg.get("wash_sales", []), symbols, today)
    buys = allocate(amount + sum(sells.values()), after, tilted, skip=wash)

    held = sum(holdings.values())
    out(f"\n{account.title()} IRA   Holdings ${held:,.2f}   Investing ${amount:,.2f}\n")
    counted = {*weights, *(o for held_others in stand_ins.values() for o in held_others)}
    if ignored := ignored_line(snap["holdings"], counted, snap.get("unpriced", ())):
        out(ignored + "\n")
    waiting = snap["cash"] - cfg["cash_buffer"] - amount
    if simulate is None and waiting >= MIN_ORDER:
        out(f"${waiting:,.2f} is waiting for later runs because of your ${cfg['max_per_run']:,.0f} limit\n")
    out("HOLDING  NOW%  TARGET%  TILTED%  VS NORMAL PRICE" + ("      SELL" if rebalance else "") + "       BUY")
    for s in symbols:
        now = 100 * holdings.get(s, 0) / held if held else 0
        out(f"{s:<7}{now:6.1f}{100 * weights[s]:9.1f}{100 * tilted[s]:9.1f}"
            f"{f'{-100 * cheap[s]:+.0f}%' if s in cheap else '-':>17}"
            + (f"{sells.get(s, 0):10,.2f}" if rebalance else "") + f"{buys.get(s, 0):10,.2f}")
    out("")
    for line in contribution_lines(cfg, today):
        out(line)
    out("Dividends: DRIP on, each holding buys more of itself" if cfg["drip"] else
        "Dividends: DRIP off, they arrive as cash and are invested by this plan")
    for s, why in blocked.items():
        out(f"NOT BUYING {s}: {why}")
        if why.startswith("failed"):
            options = [o for o, c in same_type(universe, group["list"][s]["type"], s).items() if passed_screen(c)]
            if options:
                out(f"  Same type, passed the {universe['quarter']} screen: {', '.join(options)} "
                    "(swap with setup_wizard.py --step picks)")
    for s, until in wash.items():
        out(f"NOT BUYING {s} until {until + timedelta(days=1)}: it's within 30 days of a loss sale "
            "in a taxable account, and buying it here could cancel that loss (wash sale)")
    if wash:
        out(f"  If DRIP is on for {', '.join(wash)} in this IRA, turn it off until then: "
            "a reinvested dividend counts as a purchase")
    for s, held_others in stand_ins.items():
        for o, value in held_others.items():
            out(f"{o}: your ${value:,.2f} counts toward {s}'s target (same type)")
    unset = [s for s, w in cfg["targets"].items() if w is None]
    if unset:
        out(f"No weight set: {', '.join(unset)}")
    if len(cheap) < 2:
        out("Valuation lean is off: it needs at least two current valuations (setup_wizard.py --step valuations)")
    else:
        for s, why in skipped.items():
            out(f"No valuation tilt for {s}: {why}")
    if mixed_sources(cfg["valuations"], cheap):
        out("CHECK VALUATIONS: P/E figures come from different sources, so the lean may be misleading")

    if not buys and not sells:
        out("\nNothing to do.")
        return []
    if simulate is not None:
        out("\nPretend plan. No ticket was written and no orders were placed.")
        return []
    if isinstance(api, HoldingsFile):
        out(f"\nTicket: {write_ticket(account, sells, buys)}\nNo orders were placed. Place these yourself"
            + (", and let the sells finish before the buys." if sells else "."))
        return []
    if not execute:
        out("\nPlan only. No orders were placed.")
        return []

    if not api.call("/v2/clock")["is_open"]:
        raise BotError("the market is closed, so no orders were placed")
    pending = [o["symbol"] for o in api.call("/v2/orders", status="open", limit=500)
               if o["symbol"] in weights]
    if pending:
        raise BotError(f"orders still open for {', '.join(pending)}; not adding more")

    side, orders = ("sell", sells) if sells else ("buy", buys)
    placed = []
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    for s, dollars in orders.items():
        # One id per holding, side and day: Alpaca rejects a repeat, so a double run can't double up.
        order = api.call("/v2/orders", body={
            "symbol": s, "notional": f"{dollars:.2f}", "side": side, "type": "market",
            "time_in_force": "day", "client_order_id": f"qoa-{account}-{day}-{side}-{s}"})
        placed.append((side, s, dollars, order["id"]))
        log(account, side, s, dollars, order["id"])
        out(f"Submitted (paper): {side} ${dollars:,.2f} of {s}")
    if sells:
        out("Sells first. When they fill, run again with --execute (without --rebalance) to buy.")
    return placed


def log(account, side, symbol, dollars, order_id):
    path = DATA / "orders" / "paper_orders.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time_utc", "account", "side", "symbol", "dollars", "order_id"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), account, side,
                    symbol, f"{dollars:.2f}", order_id])


def connect(env, account):
    mode = (env.get("MODE") or "paper").lower()
    if mode == "ticket":
        return HoldingsFile(DATA / f"{account}_holdings.csv", Alpaca(env))
    if mode != "paper":
        raise BotError(f"MODE must be paper or ticket, not {mode}")
    return Alpaca(env)


def main(argv=None):
    p = argparse.ArgumentParser(description="Quality on Autopilot for IRAs")
    p.add_argument("--account", choices=ACCOUNTS, help="which IRA (default: ACCOUNT in .env)")
    p.add_argument("--simulate", type=float, metavar="DOLLARS", help="plan a pretend contribution")
    p.add_argument("--rebalance", action="store_true", help="also trim holdings far above target")
    p.add_argument("--execute", action="store_true", help="paper mode: place practice orders")
    args = p.parse_args(argv)
    report = []

    def out(line=""):
        print(line)
        report.append(str(line))

    error = None
    try:
        if args.simulate is not None and (args.execute or args.simulate <= 0):
            raise BotError("--simulate needs a positive amount and can't be used with --execute")
        env = load_env()
        account = pick_account(env, args.account)
        cfg = load_config(account)
        api = connect(env, account)
        out("Ticket mode: you place the orders" if isinstance(api, HoldingsFile)
            else "Alpaca paper account (practice money, not a real IRA)")
        run(cfg, api, args.execute, args.simulate, out, args.rebalance)
    except KeyError as e:
        error = f"STOPPED: missing setting or field {e}"
    except (BotError, ValueError) as e:
        error = f"STOPPED: {e}"
    if error:
        out(error)
    reports = DATA / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    (reports / f"run_{stamp}.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
